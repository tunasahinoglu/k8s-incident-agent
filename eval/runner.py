"""Evaluation runner for offline replay and live kind cluster scenarios.

Examples:
  uv run --env-file .env python -m eval.runner --mode offline
  uv run --env-file .env python -m eval.runner --mode offline --runs 3 --model gpt-4.1-mini
  uv run --env-file .env python -m eval.runner --mode live --scenarios oom-after-deploy --record-fixtures
"""

import argparse
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool

from agent.config import Settings, get_settings
from agent.guardrails import UsageTracker
from agent.investigator import investigate
from agent.llm import make_llm
from agent.nodes.triage import run_triage
from agent.rca import write_rca
from agent.runner import format_error
from agent.tools import INVESTIGATION_TOOLS
from eval.compare import load_reports, render_comparison
from eval.replay import FIXTURES_DIR, FixtureRecorder, build_replay_tools, load_fixture
from eval.report import REPORTS_DIR, save_report
from eval.scenarios import SCENARIOS_DIR, Scenario, load_scenarios
from eval.scorer import ScenarioScore, aggregate_scores, failed_score, judge_explanation, score_rca

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_script(relative_path: str) -> None:
    script = REPO_ROOT / relative_path
    subprocess.run([str(script)], cwd=REPO_ROOT, check=True)


def _wait_for_alert(alertname: str, service: str, alertmanager_url: str, timeout: int = 360) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{alertmanager_url}/api/v2/alerts", timeout=5)
            for item in resp.json():
                labels = item.get("labels", {})
                if (
                    item.get("status", {}).get("state") == "active"
                    and labels.get("alertname") == alertname
                    and labels.get("service") == service
                ):
                    return
        except httpx.HTTPError:
            pass
        time.sleep(10)
    raise TimeoutError(f"Alert {alertname} (service={service}) did not fire within {timeout}s")


def evaluate_once(
    scenario: Scenario,
    *,
    llm: BaseChatModel,
    tools: list[BaseTool],
    settings: Settings,
    run_index: int,
    recorder: FixtureRecorder | None = None,
    judge_llm: BaseChatModel | None = None,
) -> ScenarioScore:
    alert = scenario.to_alert()
    usage = UsageTracker(settings.max_tokens_per_incident)
    started = time.monotonic()

    def on_tool_call(step: int, tool_name: str, args: dict[str, Any], output: str, duration_ms: int) -> None:
        if recorder is not None:
            recorder.record(tool_name, args, output)

    try:
        triage = run_triage(alert, llm, usage)
        result = investigate(
            alert=alert,
            llm=llm,
            tools=tools,
            usage=usage,
            on_tool_call=on_tool_call,
            max_iterations=settings.max_iterations,
            triage=triage,
        )
        rca = write_rca(llm, result.messages, usage, result.tool_calls)
    except Exception as exc:  # noqa: BLE001
        return failed_score(
            scenario,
            run_index=run_index,
            time_to_rca_seconds=time.monotonic() - started,
            error=format_error(exc),
        )

    elapsed = time.monotonic() - started
    cost = usage.cost_usd(settings.llm_price_input_per_mtok, settings.llm_price_output_per_mtok)
    score = score_rca(
        scenario,
        rca,
        run_index=run_index,
        time_to_rca_seconds=elapsed,
        iterations=result.iterations,
        tool_calls=result.tool_calls,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=cost,
    )
    if judge_llm is not None:
        verdict = judge_explanation(scenario, rca, judge_llm)
        if verdict is not None:
            score.judge_score = verdict.score
            score.judge_reason = verdict.reason
    return score


def run_eval(
    *,
    mode: str,
    runs: int,
    scenario_ids: list[str] | None,
    use_judge: bool,
    record_fixtures: bool,
    synthetic_alert: bool,
    alertmanager_url: str,
    llm_override: Any | None = None,
    scenarios_dir: Path = SCENARIOS_DIR,
    fixtures_dir: Path = FIXTURES_DIR,
    reports_dir: Path = REPORTS_DIR,
) -> tuple[dict[str, Any], Path, Path]:
    settings = get_settings()
    include_git = mode == "offline"
    scenarios = load_scenarios(scenarios_dir, only_ids=scenario_ids, include_git=include_git)
    if not scenarios:
        raise SystemExit("No matching scenarios found.")

    llm: Any = llm_override if llm_override is not None else make_llm(settings)
    judge_llm: Any = llm if use_judge else None

    scores: list[ScenarioScore] = []
    for scenario in scenarios:
        for run_idx in range(1, runs + 1):
            print(f"[{mode}] {scenario.id} (run {run_idx}/{runs}) ...", flush=True)
            recorder = FixtureRecorder(scenario.id) if (mode == "live" and record_fixtures) else None
            if mode == "offline":
                fixture = load_fixture(scenario.id, fixtures_dir)
                tools = build_replay_tools(fixture)
                score = evaluate_once(
                    scenario,
                    llm=llm,
                    tools=tools,
                    settings=settings,
                    run_index=run_idx,
                    judge_llm=judge_llm,
                )
            else:
                _run_script(scenario.reset)
                try:
                    _run_script(scenario.inject)
                    if synthetic_alert:
                        time.sleep(20)
                    else:
                        _wait_for_alert(scenario.alert.name, scenario.alert.service, alertmanager_url)
                    score = evaluate_once(
                        scenario,
                        llm=llm,
                        tools=INVESTIGATION_TOOLS,
                        settings=settings,
                        run_index=run_idx,
                        recorder=recorder,
                        judge_llm=judge_llm,
                    )
                    if recorder is not None:
                        saved = recorder.save(fixtures_dir)
                        print(f"  recorded fixture -> {saved}")
                finally:
                    _run_script(scenario.reset)

            status = "PASS" if score.category_correct else "FAIL"
            expected_cat = scenario.expected.root_cause_category
            print(
                f"  {status}  cat={score.predicted_category} (expected {expected_cat})  "
                f"action={score.predicted_action}  time={score.time_to_rca_seconds:.1f}s  "
                f"tokens={score.prompt_tokens + score.completion_tokens}"
            )
            scores.append(score)

    aggregate = aggregate_scores(scores)
    json_path, md_path = save_report(
        model=settings.llm_model,
        provider=settings.llm_provider,
        mode=mode,
        runs_per_scenario=runs,
        scores=scores,
        aggregate=aggregate,
        reports_dir=reports_dir,
    )
    (reports_dir / "comparison.md").write_text(render_comparison(load_reports(reports_dir)))
    return aggregate, json_path, md_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the k8s incident agent across fault scenarios.")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--model", default="", help="Override LLM_MODEL env var.")
    parser.add_argument("--runs", type=int, default=1, help="Number of repetitions per scenario (k).")
    parser.add_argument("--scenarios", default="", help="Comma-separated scenario IDs to run.")
    parser.add_argument("--judge", action="store_true", help="Enable optional LLM-as-judge scoring.")
    parser.add_argument(
        "--record-fixtures", action="store_true", help="Record live tool outputs to fixtures."
    )
    parser.add_argument(
        "--synthetic-alert", action="store_true", help="Live mode: skip waiting for Alertmanager."
    )
    parser.add_argument("--alertmanager-url", default="http://localhost:9093")
    parser.add_argument(
        "--min-accuracy", type=float, default=0.0, help="Fail with exit 1 below this accuracy."
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.model:
        os.environ["LLM_MODEL"] = args.model
        get_settings.cache_clear()

    selected = [s.strip() for s in args.scenarios.split(",") if s.strip()] or None
    aggregate, json_path, md_path = run_eval(
        mode=args.mode,
        runs=max(args.runs, 1),
        scenario_ids=selected,
        use_judge=args.judge,
        record_fixtures=args.record_fixtures,
        synthetic_alert=args.synthetic_alert,
        alertmanager_url=args.alertmanager_url,
    )
    print(f"\nReport written to {md_path} and {json_path}")
    print(
        f"Category accuracy: {aggregate['category_accuracy'] * 100:.0f}%  "
        f"Action: {aggregate['action_accuracy'] * 100:.0f}%  "
        f"Change correlation: {aggregate['change_correlation_accuracy'] * 100:.0f}%  "
        f"Avg time: {aggregate['avg_time_seconds']:.1f}s  "
        f"Total cost: ${aggregate['total_cost_usd']:.4f}"
    )
    if args.min_accuracy > 0 and aggregate["category_accuracy"] < args.min_accuracy:
        acc = aggregate["category_accuracy"]
        raise SystemExit(f"FAILED eval gate: category_accuracy {acc:.2f} < {args.min_accuracy:.2f}")


if __name__ == "__main__":
    main()
