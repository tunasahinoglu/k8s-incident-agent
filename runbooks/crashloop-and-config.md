# Runbook: CrashLoopBackOff, bad configuration and missing secrets

## Symptoms

- Alert `PodContainerWaiting` with `CrashLoopBackOff` or `CreateContainerConfigError`, or `HighErrorRate` on a service after a config change.
- Application exits on startup with a missing env var message, or fails to connect to an upstream URL.

## Diagnosis

1. For `CreateContainerConfigError`, check `get_events` and `describe_pod` for missing Secret or ConfigMap references (`secret "..." not found`).
2. For `CrashLoopBackOff` with exit code 1, read `get_pod_logs(..., previous=true)` for startup validation errors.
3. Run `rollout_history` and `argocd_app_history` to compare env vars (such as `PAYMENT_URL`, `ORDERS_URL`, `DB_URL`) against the previous working revision.

## Safe remediation

- If a recent rollout changed an env var or ConfigMap reference, use `rollback_deployment`.
- If a Kubernetes Secret is missing from the cluster (`missing_secret`), recommend `manual_investigation` (or recreating the Secret via GitOps) since the executor never writes Secrets.
- Categories: `misconfiguration` or `missing_secret`.
