# Runbook: ImagePullBackOff and bad image tag

## Symptoms

- Alert `PodContainerWaiting` with reason `ImagePullBackOff` or `ErrImagePull`.
- A new ReplicaSet cannot start pods while the previous ReplicaSet may still be serving traffic.

## Diagnosis

1. Run `describe_pod` to see the exact container image and waiting message.
2. Run `get_events` filtered by the pod name to confirm `Failed` / `ErrImagePull` messages and whether the image tag is missing or unauthorized.
3. Run `rollout_history` and `argocd_app_history` to confirm which revision changed the container image tag.

## Safe remediation

- Use `rollback_deployment` to revert to the previous working image tag.
- Category: `image_pull_failure`.
