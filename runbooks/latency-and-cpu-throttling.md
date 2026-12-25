# Runbook: High latency and CPU throttling

## Symptoms

- Alert `HighLatencyP95` (> 500ms) or `CPUThrottlingHigh` (> 25% throttled CFS periods).
- Pods are still `Running` and `Ready`, but responses are slow.

## Diagnosis

1. Run `get_deployment` and `rollout_history` on the affected service and its downstream dependencies to check for `FAULT_LATENCY_MS` or lowered CPU limits (`limits.cpu`).
2. Run `query_prometheus` to verify which service in the call chain (`frontend`, `orders`, `payment`) actually shows the latency jump or CFS CPU throttling.
3. Check `argocd_app_history` to correlate the start of latency with a recent deploy.

## Safe remediation

- If `FAULT_LATENCY_MS` or a tight CPU limit came from a recent rollout, use `rollback_deployment`.
- If CPU throttling is caused by an overly small `limits.cpu` (for example `20m` or `50m`), use `patch_resource_limits` with a higher `cpu_limit` (for example `500m`).
- Categories: `performance_degradation` (injected/downstream latency) or `resource_starvation` (CPU throttling).
