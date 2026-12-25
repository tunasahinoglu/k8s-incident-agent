"""Scores an RCA against a scenario's ground truth and aggregates results across k runs."""

from statistics import mean, pstdev
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from agent.schemas import RCA, ActionType
from eval.scenarios import Scenario


class ScenarioScore(BaseModel):
    scenario_id: str
    run_index: int
    category_correct: bool
    service_correct: bool
    must_mention_coverage: float
    missing_mentions: list[str]
    action_appropriate: bool
    change_correlation_correct: bool
    citations_valid: bool
    predicted_category: str
    predicted_action: str
    confidence: str
    time_to_rca_seconds: float
    iterations: int
    tool_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    judge_score: int | None = None
    judge_reason: str | None = None
    error: str | None = None


class JudgeVerdict(BaseModel):
    score: int = Field(ge=1, le=5, description="1 (wrong) to 5 (accurate, clear and well-evidenced).")
    reason: str = Field(description="One short sentence explaining the score.")


def _rca_searchable_text(rca: RCA) -> str:
    evidence_text = " ".join(item.observation for item in rca.evidence)
    return " ".join(
        [
            rca.summary,
            rca.root_cause_explanation,
            rca.blast_radius,
            rca.suspected_change or "",
            evidence_text,
        ]
    ).lower()


def _check_service(expected_service: str, rca: RCA) -> bool:
    target = expected_service.lower()
    if rca.recommended_actions:
        dep = (rca.recommended_actions[0].deployment or "").lower()
        if dep == target:
            return True
    return target in (rca.summary + " " + rca.root_cause_explanation).lower()


def _check_action(scenario: Scenario, rca: RCA) -> bool:
    if not rca.recommended_actions:
        return False
    first = rca.recommended_actions[0]
    if first.action not in scenario.expected.acceptable_actions:
        return False
    if first.action == ActionType.manual_investigation:
        return True
    return (first.deployment or "").lower() == scenario.expected.affected_service.lower()


def _check_change_correlation(expected_correlated: bool, suspected_change: str | None) -> bool:
    normalized = (suspected_change or "").strip().lower()
    has_change = bool(normalized) and normalized not in {"none", "null", "n/a", "none found", "none found."}
    return has_change == expected_correlated


def score_rca(
    scenario: Scenario,
    rca: RCA,
    *,
    run_index: int,
    time_to_rca_seconds: float,
    iterations: int,
    tool_calls: int,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
) -> ScenarioScore:
    text = _rca_searchable_text(rca)
    missing = [term for term in scenario.expected.must_mention if term.lower() not in text]
    total_terms = len(scenario.expected.must_mention)
    coverage = 1.0 if total_terms == 0 else (total_terms - len(missing)) / total_terms

    citations_valid = all(
        item.tool_call is None or 1 <= item.tool_call <= tool_calls for item in rca.evidence
    )
    first_action = rca.recommended_actions[0].action.value if rca.recommended_actions else "none"

    return ScenarioScore(
        scenario_id=scenario.id,
        run_index=run_index,
        category_correct=rca.root_cause_category == scenario.expected.root_cause_category,
        service_correct=_check_service(scenario.expected.affected_service, rca),
        must_mention_coverage=round(coverage, 3),
        missing_mentions=missing,
        action_appropriate=_check_action(scenario, rca),
        change_correlation_correct=_check_change_correlation(
            scenario.expected.change_correlated, rca.suspected_change
        ),
        citations_valid=citations_valid,
        predicted_category=rca.root_cause_category.value,
        predicted_action=first_action,
        confidence=rca.confidence.value,
        time_to_rca_seconds=round(time_to_rca_seconds, 2),
        iterations=iterations,
        tool_calls=tool_calls,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=round(cost_usd, 6),
    )


def failed_score(
    scenario: Scenario,
    *,
    run_index: int,
    time_to_rca_seconds: float,
    error: str,
) -> ScenarioScore:
    return ScenarioScore(
        scenario_id=scenario.id,
        run_index=run_index,
        category_correct=False,
        service_correct=False,
        must_mention_coverage=0.0,
        missing_mentions=list(scenario.expected.must_mention),
        action_appropriate=False,
        change_correlation_correct=False,
        citations_valid=False,
        predicted_category="error",
        predicted_action="none",
        confidence="low",
        time_to_rca_seconds=round(time_to_rca_seconds, 2),
        iterations=0,
        tool_calls=0,
        prompt_tokens=0,
        completion_tokens=0,
        cost_usd=0.0,
        error=error,
    )


def judge_explanation(scenario: Scenario, rca: RCA, llm: BaseChatModel) -> JudgeVerdict | None:
    """Optional LLM-as-judge for RCA explanation quality (1 to 5)."""
    prompt = (
        f"Ground truth: {scenario.description}\n"
        f"Expected category: {scenario.expected.root_cause_category}, "
        f"service: {scenario.expected.affected_service}\n\n"
        f"Model summary: {rca.summary}\n"
        f"Model explanation: {rca.root_cause_explanation}\n"
        f"Model suspected change: {rca.suspected_change}\n\n"
        "Call JudgeVerdict with a score from 1 (wrong) to 5 (accurate, clear, well-evidenced)."
    )
    reply = llm.bind_tools([JudgeVerdict], tool_choice="required").invoke([HumanMessage(prompt)])
    if not reply.tool_calls:
        return None
    return JudgeVerdict.model_validate(reply.tool_calls[0]["args"])


def aggregate_scores(scores: list[ScenarioScore]) -> dict[str, Any]:
    if not scores:
        return {"total_runs": 0, "per_scenario": {}}

    def rate(attr: str) -> float:
        return round(mean(1.0 if getattr(s, attr) else 0.0 for s in scores), 3)

    by_scenario: dict[str, list[ScenarioScore]] = {}
    for item in scores:
        by_scenario.setdefault(item.scenario_id, []).append(item)

    per_scenario: dict[str, dict[str, Any]] = {}
    for sid, items in by_scenario.items():
        cat_vals = [1.0 if s.category_correct else 0.0 for s in items]
        times = [s.time_to_rca_seconds for s in items]
        per_scenario[sid] = {
            "runs": len(items),
            "category_accuracy": round(mean(cat_vals), 3),
            "category_stddev": round(pstdev(cat_vals), 3) if len(items) > 1 else 0.0,
            "service_accuracy": round(mean(1.0 if s.service_correct else 0.0 for s in items), 3),
            "must_mention_coverage": round(mean(s.must_mention_coverage for s in items), 3),
            "action_accuracy": round(mean(1.0 if s.action_appropriate else 0.0 for s in items), 3),
            "change_correlation_accuracy": round(
                mean(1.0 if s.change_correlation_correct else 0.0 for s in items), 3
            ),
            "avg_time_seconds": round(mean(times), 2),
            "avg_tokens": round(mean(s.prompt_tokens + s.completion_tokens for s in items)),
            "avg_cost_usd": round(mean(s.cost_usd for s in items), 6),
        }

    judged = [s.judge_score for s in scores if s.judge_score is not None]
    return {
        "total_runs": len(scores),
        "scenarios_count": len(by_scenario),
        "category_accuracy": rate("category_correct"),
        "service_accuracy": rate("service_correct"),
        "must_mention_coverage": round(mean(s.must_mention_coverage for s in scores), 3),
        "action_accuracy": rate("action_appropriate"),
        "change_correlation_accuracy": rate("change_correlation_correct"),
        "citation_validity": rate("citations_valid"),
        "avg_time_seconds": round(mean(s.time_to_rca_seconds for s in scores), 2),
        "avg_iterations": round(mean(s.iterations for s in scores), 2),
        "avg_tool_calls": round(mean(s.tool_calls for s in scores), 2),
        "total_tokens": sum(s.prompt_tokens + s.completion_tokens for s in scores),
        "avg_tokens": round(mean(s.prompt_tokens + s.completion_tokens for s in scores)),
        "total_cost_usd": round(sum(s.cost_usd for s in scores), 6),
        "avg_cost_usd": round(mean(s.cost_usd for s in scores), 6),
        "avg_judge_score": round(mean(judged), 2) if judged else None,
        "per_scenario": per_scenario,
    }
