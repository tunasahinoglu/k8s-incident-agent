"""Allowlisted remediation actions.

Every action is a typed Python function with strict parameter checks and runs under the
separate `incident-agent-executor` ServiceAccount (no delete, no Secrets, demo namespace only).
The LLM never runs arbitrary commands.
"""

import re
from datetime import UTC, datetime
from typing import Any

from kubernetes import client
from kubernetes.client.rest import ApiException

from agent.config import get_settings
from agent.k8s_auth import executor_clients
from agent.schemas import EXECUTABLE_ACTIONS, ActionType, ExecutionResult, RecommendedAction

REVISION_ANNOTATION = "deployment.kubernetes.io/revision"
CHANGE_CAUSE_ANNOTATION = "kubernetes.io/change-cause"
DEPLOYMENT_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
MEMORY_RE = re.compile(r"^(\d+)(Mi|Gi)$")
CPU_RE = re.compile(r"^(\d+)(m)?$|^(\d+\.\d+)$")

MIN_REPLICAS, MAX_REPLICAS = 1, 5
MIN_MEMORY_MI, MAX_MEMORY_MI = 32, 1024
MIN_CPU_MILLI, MAX_CPU_MILLI = 50, 2000


def validate_deployment_name(name: str) -> str:
    clean = name.strip()
    if not clean or len(clean) > 63 or not DEPLOYMENT_NAME_RE.match(clean):
        raise ValueError(f"invalid deployment name: {name!r}")
    return clean


def validate_replicas(replicas: int | None) -> int:
    if replicas is None or not MIN_REPLICAS <= replicas <= MAX_REPLICAS:
        raise ValueError(f"replicas must be between {MIN_REPLICAS} and {MAX_REPLICAS}, got {replicas!r}")
    return replicas


def validate_memory_limit(value: str) -> str:
    match = MEMORY_RE.match(value.strip())
    if not match:
        raise ValueError(f"memory_limit must look like '256Mi' or '1Gi', got {value!r}")
    amount, unit = int(match.group(1)), match.group(2)
    mi = amount * 1024 if unit == "Gi" else amount
    if not MIN_MEMORY_MI <= mi <= MAX_MEMORY_MI:
        raise ValueError(f"memory_limit must be between {MIN_MEMORY_MI}Mi and {MAX_MEMORY_MI}Mi")
    return value.strip()


def validate_cpu_limit(value: str) -> str:
    clean = value.strip()
    match = CPU_RE.match(clean)
    if not match:
        raise ValueError(f"cpu_limit must look like '500m' or '1', got {value!r}")
    if match.group(3):
        milli = int(float(match.group(3)) * 1000)
    elif match.group(2) == "m":
        milli = int(match.group(1))
    else:
        milli = int(match.group(1)) * 1000
    if not MIN_CPU_MILLI <= milli <= MAX_CPU_MILLI:
        raise ValueError(f"cpu_limit must be between {MIN_CPU_MILLI}m and {MAX_CPU_MILLI}m")
    return clean


def pick_rollback_replicaset(
    deployment_name: str,
    current_revision: int,
    replica_sets: list[client.V1ReplicaSet],
    target_revision: int | None = None,
) -> tuple[int, client.V1ReplicaSet]:
    """Select the target ReplicaSet to restore. Defaults to the latest revision before current."""
    owned: list[tuple[int, client.V1ReplicaSet]] = []
    for rs in replica_sets:
        refs = rs.metadata.owner_references or [] if rs.metadata else []
        if not any(ref.name == deployment_name for ref in refs):
            continue
        annotations = (rs.metadata.annotations or {}) if rs.metadata else {}
        rev = int(annotations.get(REVISION_ANNOTATION, 0))
        if rev > 0:
            owned.append((rev, rs))
    owned.sort(key=lambda pair: pair[0])

    if target_revision is not None:
        for rev, rs in owned:
            if rev == target_revision:
                return rev, rs
        raise ValueError(f"revision {target_revision} not found for deployment {deployment_name}")

    older = [(rev, rs) for rev, rs in owned if rev < current_revision]
    if not older:
        raise ValueError(f"no older revision found to roll back deployment {deployment_name}")
    return older[-1]


def rollback_deployment(deployment: str, revision: int | None = None) -> ExecutionResult:
    name = validate_deployment_name(deployment)
    ns = get_settings().target_namespace
    _, apps = executor_clients()

    dep = apps.read_namespaced_deployment(name, ns)
    annotations = (dep.metadata.annotations or {}) if dep.metadata else {}
    current_rev = int(annotations.get(REVISION_ANNOTATION, 0))
    replica_sets = apps.list_namespaced_replica_set(ns).items

    target_rev, target_rs = pick_rollback_replicaset(name, current_rev, replica_sets, revision)
    template = target_rs.spec.template
    # Strip pod-template-hash so the Deployment controller computes a clean hash for the rollout.
    if template.metadata and template.metadata.labels:
        template.metadata.labels.pop("pod-template-hash", None)

    dep.spec.template = template
    dep.metadata.annotations = {
        **annotations,
        CHANGE_CAUSE_ANNOTATION: f"rollback to revision {target_rev} by incident-agent",
    }
    apps.replace_namespaced_deployment(name, ns, dep)
    return ExecutionResult(
        action=ActionType.rollback_deployment,
        deployment=name,
        ok=True,
        summary=f"Rolled back deployment/{name} from revision {current_rev} to revision {target_rev}.",
        details={"from_revision": current_rev, "to_revision": target_rev},
    )


def restart_deployment(deployment: str) -> ExecutionResult:
    name = validate_deployment_name(deployment)
    ns = get_settings().target_namespace
    _, apps = executor_clients()

    restarted_at = datetime.now(UTC).isoformat()
    patch = {
        "spec": {
            "template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": restarted_at}}}
        }
    }
    apps.patch_namespaced_deployment(name, ns, patch)
    return ExecutionResult(
        action=ActionType.restart_deployment,
        deployment=name,
        ok=True,
        summary=f"Triggered rolling restart of deployment/{name}.",
        details={"restarted_at": restarted_at},
    )


def scale_deployment(deployment: str, replicas: int | None) -> ExecutionResult:
    name = validate_deployment_name(deployment)
    count = validate_replicas(replicas)
    ns = get_settings().target_namespace
    _, apps = executor_clients()

    apps.patch_namespaced_deployment_scale(name, ns, {"spec": {"replicas": count}})
    return ExecutionResult(
        action=ActionType.scale_deployment,
        deployment=name,
        ok=True,
        summary=f"Scaled deployment/{name} to {count} replica(s).",
        details={"replicas": count},
    )


def patch_resource_limits(
    deployment: str, memory_limit: str | None = None, cpu_limit: str | None = None
) -> ExecutionResult:
    name = validate_deployment_name(deployment)
    limits: dict[str, str] = {}
    if memory_limit:
        limits["memory"] = validate_memory_limit(memory_limit)
    if cpu_limit:
        limits["cpu"] = validate_cpu_limit(cpu_limit)
    if not limits:
        raise ValueError("patch_resource_limits needs memory_limit and/or cpu_limit")

    ns = get_settings().target_namespace
    _, apps = executor_clients()
    dep = apps.read_namespaced_deployment(name, ns)
    container_name = dep.spec.template.spec.containers[0].name

    patch: dict[str, Any] = {
        "spec": {
            "template": {"spec": {"containers": [{"name": container_name, "resources": {"limits": limits}}]}}
        }
    }
    apps.patch_namespaced_deployment(name, ns, patch)
    return ExecutionResult(
        action=ActionType.patch_resource_limits,
        deployment=name,
        ok=True,
        summary=f"Updated limits on deployment/{name} ({container_name}): {limits}.",
        details={"container": container_name, "limits": limits},
    )


def execute_action(action: RecommendedAction) -> ExecutionResult:
    """Dispatch an approved action to its allowlisted function. Never runs arbitrary commands."""
    deployment = action.deployment or ""
    if action.action not in EXECUTABLE_ACTIONS:
        return ExecutionResult(
            action=action.action,
            deployment=deployment,
            ok=False,
            summary=f"Action '{action.action}' is not executable by the agent.",
        )
    try:
        if action.action == ActionType.rollback_deployment:
            return rollback_deployment(deployment, action.revision)
        if action.action == ActionType.restart_deployment:
            return restart_deployment(deployment)
        if action.action == ActionType.scale_deployment:
            return scale_deployment(deployment, action.replicas)
        if action.action == ActionType.patch_resource_limits:
            return patch_resource_limits(deployment, action.memory_limit, action.cpu_limit)
    except (ValueError, RuntimeError) as exc:
        return ExecutionResult(action=action.action, deployment=deployment, ok=False, summary=str(exc))
    except ApiException as exc:
        return ExecutionResult(
            action=action.action,
            deployment=deployment,
            ok=False,
            summary=f"Kubernetes API rejected the action (HTTP {exc.status}): {exc.reason}",
        )
    return ExecutionResult(
        action=action.action, deployment=deployment, ok=False, summary="Unsupported action."
    )
