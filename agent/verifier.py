"""Post-remediation verifier: waits for rollout and checks pod health plus alert metrics."""

import time

import httpx
from kubernetes import client
from kubernetes.client.rest import ApiException

from agent.config import get_settings
from agent.k8s_auth import executor_clients
from agent.schemas import Alert, VerificationResult

BAD_WAITING_REASONS = {
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "CreateContainerConfigError",
    "CreateContainerError",
}

# Short-window instant checks for metric-driven alerts (avoids waiting 5m for old alert windows).
METRIC_CHECKS: dict[str, tuple[str, float, str]] = {
    "HighErrorRate": (
        'sum(rate(http_requests_total{{namespace="{ns}",service="{svc}",status=~"5.."}}[1m])) '
        '/ clamp_min(sum(rate(http_requests_total{{namespace="{ns}",service="{svc}"}}[1m])), 0.001)',
        0.05,
        "5xx error ratio",
    ),
    "HighLatencyP95": (
        "histogram_quantile(0.95, sum by (le) (rate(http_request_duration_highr_seconds_bucket"
        '{{namespace="{ns}",service="{svc}"}}[1m])))',
        0.5,
        "p95 latency (s)",
    ),
    "CPUThrottlingHigh": (
        'sum(rate(container_cpu_cfs_throttled_periods_total{{namespace="{ns}",container="{svc}"}}[1m])) '
        "/ clamp_min("
        'sum(rate(container_cpu_cfs_periods_total{{namespace="{ns}",container="{svc}"}}[1m])), 0.001)',
        0.25,
        "CPU throttling ratio",
    ),
}


def deployment_is_healthy(dep: client.V1Deployment) -> bool:
    desired = dep.spec.replicas or 0
    if desired < 1:
        return False
    status = dep.status
    return (
        (status.observed_generation or 0) >= (dep.metadata.generation or 0)
        and (status.updated_replicas or 0) == desired
        and (status.ready_replicas or 0) == desired
        and (status.unavailable_replicas or 0) == 0
    )


def pods_are_healthy(pods: list[client.V1Pod]) -> tuple[bool, str]:
    if not pods:
        return False, "No active pods found."
    ready_count = 0
    for pod in pods:
        if pod.metadata and pod.metadata.deletion_timestamp:
            continue
        if pod.status and pod.status.phase == "Pending":
            return False, f"Pod {pod.metadata.name} is still Pending."
        for cs in (pod.status.container_statuses or []) if pod.status else []:
            if cs.state and cs.state.waiting and cs.state.waiting.reason in BAD_WAITING_REASONS:
                return False, f"Pod {pod.metadata.name} is in {cs.state.waiting.reason}."
            if cs.ready:
                ready_count += 1
    if ready_count == 0:
        return False, "No container is Ready yet."
    return True, f"{ready_count} ready container(s), no failing pods."


def check_alert_metric(alert: Alert, service: str) -> tuple[bool, str]:
    spec = METRIC_CHECKS.get(alert.name)
    if spec is None:
        return True, f"No extra PromQL threshold needed for {alert.name}."
    template, threshold, label = spec
    settings = get_settings()
    promql = template.format(ns=settings.target_namespace, svc=service)
    try:
        resp = httpx.get(f"{settings.prometheus_url}/api/v1/query", params={"query": promql}, timeout=10)
        body = resp.json()
    except httpx.HTTPError as exc:
        return True, f"Prometheus unreachable ({exc}); relying on Kubernetes pod health."
    result = body.get("data", {}).get("result", [])
    if not result:
        return True, f"{label}: no firing samples."
    value = float(result[0]["value"][1])
    if value <= threshold:
        return True, f"{label} is {value:.3f} (<= {threshold})."
    return False, f"{label} is still {value:.3f} (> {threshold})."


def verify_recovery(
    alert: Alert,
    deployment: str,
    wait_seconds: int | None = None,
    timeout_seconds: int | None = None,
) -> VerificationResult:
    settings = get_settings()
    ns = settings.target_namespace
    wait = settings.verify_wait_seconds if wait_seconds is None else wait_seconds
    timeout = settings.verify_timeout_seconds if timeout_seconds is None else timeout_seconds

    checks: list[str] = []
    if wait > 0:
        time.sleep(wait)

    core, apps = executor_clients()
    deadline = time.monotonic() + timeout
    rollout_ok = False
    try:
        while True:
            dep = apps.read_namespaced_deployment(deployment, ns)
            if deployment_is_healthy(dep):
                rollout_ok = True
                checks.append(
                    f"Deployment/{deployment} healthy: {dep.status.ready_replicas}/{dep.spec.replicas} ready."
                )
                break
            if time.monotonic() >= deadline:
                ready = dep.status.ready_replicas or 0
                unavail = dep.status.unavailable_replicas or 0
                checks.append(
                    f"Deployment/{deployment} not healthy after {timeout}s "
                    f"(ready={ready}, unavailable={unavail})."
                )
                break
            time.sleep(3)

        pods = core.list_namespaced_pod(ns, label_selector=f"app={deployment}").items
    except ApiException as exc:
        return VerificationResult(
            recovered=False,
            summary=f"Verification failed to read cluster state (HTTP {exc.status}).",
            checks=[f"Kubernetes API error: {exc.reason}"],
        )

    pods_ok, pods_msg = pods_are_healthy(pods)
    checks.append(pods_msg)

    metric_ok, metric_msg = check_alert_metric(alert, deployment)
    checks.append(metric_msg)

    recovered = rollout_ok and pods_ok and metric_ok
    summary = (
        f"Verified recovery of {deployment}."
        if recovered
        else f"Verification did not confirm recovery of {deployment}; escalating to human."
    )
    return VerificationResult(recovered=recovered, summary=summary, checks=checks)
