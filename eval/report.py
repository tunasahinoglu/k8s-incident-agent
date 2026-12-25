"""Writes JSON and Markdown evaluation reports to eval/reports/."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.scorer import ScenarioScore

REPORTS_DIR = Path(__file__).parent / "reports"


def slugify_model(model: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", model).strip("-").lower() or "model"


def pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def render_markdown(report: dict[str, Any]) -> str:
    agg = report["aggregate"]
    lines = [
        f"# Evaluation Report: `{report['model']}`",
        "",
        f"- **Date:** {report['timestamp']}",
        f"- **Provider:** `{report['provider']}`",
        f"- **Mode:** `{report['mode']}`",
        f"- **Runs per scenario:** {report['runs_per_scenario']}",
        f"- **Scenarios:** {agg['scenarios_count']} ({agg['total_runs']} total runs)",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Root-cause category accuracy | {pct(agg['category_accuracy'])} |",
        f"| Affected-service accuracy | {pct(agg['service_accuracy'])} |",
        f"| Must-mention coverage | {pct(agg['must_mention_coverage'])} |",
        f"| Action appropriateness | {pct(agg['action_accuracy'])} |",
        f"| Change-correlation accuracy | {pct(agg['change_correlation_accuracy'])} |",
        f"| Citation validity | {pct(agg['citation_validity'])} |",
        f"| Avg time to RCA | {agg['avg_time_seconds']:.1f}s |",
        f"| Avg iterations / tool calls | {agg['avg_iterations']:.1f} / {agg['avg_tool_calls']:.1f} |",
        f"| Avg / Total tokens | {agg['avg_tokens']} / {agg['total_tokens']} |",
        f"| Avg / Total cost | ${agg['avg_cost_usd']:.4f} / ${agg['total_cost_usd']:.4f} |",
    ]
    if agg.get("avg_judge_score") is not None:
        lines.append(f"| Avg LLM-as-judge score (1–5, experimental) | {agg['avg_judge_score']:.2f} |")

    lines.extend(
        [
            "",
            "## Per-scenario results",
            "",
            "| Scenario | Category | Stddev | Service | Mentions | Action | Change | Time | Tokens | Cost |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for sid, item in agg["per_scenario"].items():
        lines.append(
            f"| `{sid}` | {pct(item['category_accuracy'])} | {item['category_stddev']:.2f} "
            f"| {pct(item['service_accuracy'])} | {pct(item['must_mention_coverage'])} "
            f"| {pct(item['action_accuracy'])} | {pct(item['change_correlation_accuracy'])} "
            f"| {item['avg_time_seconds']:.1f}s | {item['avg_tokens']} | ${item['avg_cost_usd']:.4f} |"
        )

    errors = [r for r in report["results"] if r.get("error")]
    if errors:
        lines.extend(["", "## Errors", ""])
        for err in errors:
            lines.append(f"- `{err['scenario_id']}` (run {err['run_index']}): {err['error']}")

    return "\n".join(lines) + "\n"


def save_report(
    *,
    model: str,
    provider: str,
    mode: str,
    runs_per_scenario: int,
    scores: list[ScenarioScore],
    aggregate: dict[str, Any],
    reports_dir: Path = REPORTS_DIR,
) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    stem = f"{now:%Y-%m-%d}-{slugify_model(model)}"
    report = {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": model,
        "provider": provider,
        "mode": mode,
        "runs_per_scenario": runs_per_scenario,
        "aggregate": aggregate,
        "results": [score.model_dump(mode="json") for score in scores],
    }
    json_path = reports_dir / f"{stem}.json"
    md_path = reports_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n")
    md_path.write_text(render_markdown(report))
    return json_path, md_path
