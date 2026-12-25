# Runbook: OOMKilled and memory limit exceeded

## Symptoms

- Alert `PodRestartingFrequently` or `DeploymentReplicasUnavailable`.
- Pod status is `CrashLoopBackOff` or `OOMKilled`, with last exit code `137` and reason `OOMKilled`.
- Container logs (with `previous=true`) often end abruptly right after a cache warm-up or memory allocation log line.

## Diagnosis

1. Run `describe_pod` to confirm `last exit OOMKilled (code 137)` and note `limits.memory`.
2. Run `get_pod_logs(pod_name, previous=true)` to see what the process was doing before the kernel killed it.
3. Run `rollout_history` and `argocd_app_history` to check whether a recent deploy increased memory usage (for example `MEMORY_BALLAST_MB`) or lowered the memory limit.

## Safe remediation

- If a recent rollout introduced the memory jump, prefer `rollback_deployment` to restore the last healthy revision immediately.
- If no regression occurred and legitimate traffic grew, use `patch_resource_limits` with a higher `memory_limit` (for example `256Mi`).
- Category: `resource_limit_exceeded`.
