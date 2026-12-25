# Runbook: High HTTP 5xx rate and unavailable dependencies

## Symptoms

- Alert `HighErrorRate` on `frontend` or `orders`.
- Call chain in the demo app is `frontend -> orders -> payment` (plus `orders -> orders-db`).
- An outage in a downstream service (`payment` or `orders`) causes 502 responses upstream.

## Diagnosis

1. Run `list_pods` to see if any downstream service has 0 ready pods or is missing altogether.
2. Check `get_deployment` on downstream services (`payment`, `orders`, `orders-db`) to see if `desired=0` replicas or pods are failing.
3. Read `get_pod_logs` on the alerting service to distinguish DNS/connection errors (wrong URL vs scaled-down dependency) from internal 500 errors (`FAULT_ERROR_RATE`).
4. Check `rollout_history` for recent env changes like `PAYMENT_URL` or `FAULT_ERROR_RATE`.

## Safe remediation

- If a downstream deployment was scaled to 0 replicas, use `scale_deployment` with `replicas=1` on the downstream deployment.
- If a bad config or fault env var was rolled out, use `rollback_deployment`.
- Categories: `dependency_unavailable` (downstream scaled down/unhealthy) or `misconfiguration` (wrong URL or error injection env var).
