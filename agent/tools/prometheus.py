"""Prometheus query tool. Needs Prometheus reachable at PROMETHEUS_URL (make port-forward)."""

import time

import httpx
from langchain_core.tools import tool

from agent.config import get_settings
from agent.guardrails import clean_tool_output

MAX_SERIES = 10
MAX_MINUTES = 60


def label_text(metric: dict[str, str]) -> str:
    return "{" + ", ".join(f"{k}={v}" for k, v in metric.items() if k != "__name__") + "}"


def summarize_result(data: dict) -> str:
    """Compact text for an instant (vector) or range (matrix) result."""
    series = data["result"]
    if not series:
        return "No data. The query matched nothing."
    lines = []
    for item in series[:MAX_SERIES]:
        name = item["metric"].get("__name__", "")
        if data["resultType"] == "vector":
            lines.append(f"{name}{label_text(item['metric'])} = {float(item['value'][1]):.4g}")
        else:
            values = [float(v[1]) for v in item["values"]]
            lines.append(
                f"{name}{label_text(item['metric'])} last={values[-1]:.4g} "
                f"min={min(values):.4g} max={max(values):.4g} ({len(values)} points)"
            )
    if len(series) > MAX_SERIES:
        lines.append(f"... and {len(series) - MAX_SERIES} more series")
    return "\n".join(lines)


@tool
def query_prometheus(promql: str, minutes: int = 0) -> str:
    """Run a PromQL query. minutes=0 returns the current value. minutes=N (max 60) returns
    last/min/max over the last N minutes.
    Example: sum by (service) (rate(http_requests_total{namespace="demo",status="5xx"}[2m]))"""
    settings = get_settings()
    minutes = min(max(minutes, 0), MAX_MINUTES)
    params: dict[str, str | float]
    if minutes == 0:
        url, params = "/api/v1/query", {"query": promql}
    else:
        end = time.time()
        # Scrape interval is 15s, so a smaller step would only repeat samples.
        params = {
            "query": promql,
            "start": end - minutes * 60,
            "end": end,
            "step": max(15, minutes),
        }
        url = "/api/v1/query_range"
    try:
        response = httpx.get(settings.prometheus_url + url, params=params, timeout=10)
        body = response.json()
    except httpx.HTTPError as exc:
        return f"Cannot reach Prometheus at {settings.prometheus_url}: {exc}. Continue without metrics."
    if body.get("status") != "success":
        return f"Prometheus rejected the query: {body.get('error')}"
    return clean_tool_output(summarize_result(body["data"]), settings.tool_output_max_chars)
