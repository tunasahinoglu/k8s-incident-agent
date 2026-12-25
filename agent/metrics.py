"""Prometheus metrics exposed by the incident agent at /metrics."""

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

INCIDENTS_TOTAL = Counter(
    "incidents_total",
    "Total incidents reaching each status.",
    labelnames=["status"],
)

RCA_DURATION_SECONDS = Histogram(
    "rca_duration_seconds",
    "Time from alert receipt to saved RCA, in seconds.",
    buckets=(5, 15, 30, 60, 120, 180, 300, 600),
)

LLM_TOKENS_TOTAL = Counter(
    "llm_tokens_total",
    "Total LLM tokens consumed by model and direction.",
    labelnames=["model", "direction"],
)

LLM_COST_USD_TOTAL = Counter(
    "llm_cost_usd_total",
    "Estimated LLM spend in USD by model.",
    labelnames=["model"],
)

TOOL_CALLS_TOTAL = Counter(
    "tool_calls_total",
    "Total read-only tool calls executed during investigations.",
    labelnames=["tool"],
)


def record_incident_status(status: str) -> None:
    INCIDENTS_TOTAL.labels(status=status).inc()


def record_tool_call(tool_name: str) -> None:
    TOOL_CALLS_TOTAL.labels(tool=tool_name).inc()


def record_rca_metrics(
    *,
    model: str,
    duration_seconds: float | None,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
) -> None:
    if duration_seconds is not None and duration_seconds >= 0:
        RCA_DURATION_SECONDS.observe(duration_seconds)
    if prompt_tokens > 0:
        LLM_TOKENS_TOTAL.labels(model=model, direction="prompt").inc(prompt_tokens)
    if completion_tokens > 0:
        LLM_TOKENS_TOTAL.labels(model=model, direction="completion").inc(completion_tokens)
    if cost_usd > 0:
        LLM_COST_USD_TOTAL.labels(model=model).inc(cost_usd)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
