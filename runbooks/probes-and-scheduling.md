# Runbook: Readiness probe failures and unschedulable pods

## Symptoms

- Alert `DeploymentReplicasUnavailable` with pods `Running` (`0/1 Ready`) due to failing readiness probes.
- Alert `PodUnschedulable` with pods stuck in `Pending (Unschedulable)`.

## Diagnosis

1. Run `describe_pod` to inspect `readiness_probe` path/port and `Condition Ready=False` or `Condition PodScheduled=False`.
2. Run `get_events` on the pod: look for `Unhealthy` (`Readiness probe failed: HTTP probe failed with statuscode: 404`) or `FailedScheduling` (`Insufficient cpu` / `Insufficient memory`).
3. Run `rollout_history` to see whether a recent change broke the probe path/port or set unrealistically high resource requests.

## Safe remediation

- If a recent rollout broke the readiness probe or bumped resource requests above node capacity, use `rollback_deployment`.
- Categories: `probe_failure` or `scheduling_failure`.
