"""Read-only Kubernetes tools for the investigator.

Every tool works in one namespace (TARGET_NAMESPACE). The model cannot pick another one,
which keeps the blast radius of a confused or manipulated model small.
Each tool returns text. Cluster errors (for example a wrong pod name) are returned as text too,
so the model can read the error and try again.
"""

import functools
from datetime import UTC, datetime

from kubernetes import client
from kubernetes.client.rest import ApiException
from langchain_core.tools import tool

from agent.config import get_settings
from agent.guardrails import clean_tool_output, is_secret_name
from agent.k8s_auth import reader_clients

MAX_LOG_LINES = 100
MAX_EVENTS = 25
MAX_REVISIONS = 6
REVISION = "deployment.kubernetes.io/revision"


def kube_clients() -> tuple[client.CoreV1Api, client.AppsV1Api]:
    core, apps, _ = reader_clients()
    return core, apps


def returns_api_errors_as_text(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ApiException as exc:
            return f"Kubernetes API error {exc.status}: {exc.reason}"

    return wrapper


def namespace() -> str:
    return get_settings().target_namespace


def finish(text: str, keep: str = "start") -> str:
    return clean_tool_output(text, get_settings().tool_output_max_chars, keep)


# ---- formatting helpers (pure functions, tested without a cluster) ----


def format_age(timestamp: datetime | None, now: datetime | None = None) -> str:
    if timestamp is None:
        return "?"
    seconds = int(((now or datetime.now(UTC)) - timestamp).total_seconds())
    if seconds < 120:
        return f"{seconds}s"
    if seconds < 7200:
        return f"{seconds // 60}m"
    if seconds < 172800:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def container_state_text(status: client.V1ContainerStatus) -> str:
    """Current state plus the last crash reason, like 'CrashLoopBackOff, last exit OOMKilled'."""
    state, last = status.state, status.last_state
    if state and state.waiting:
        text = state.waiting.reason or "Waiting"
        if state.waiting.message:
            text += f" ({state.waiting.message})"
    elif state and state.terminated:
        text = f"Terminated: {state.terminated.reason} (exit {state.terminated.exit_code})"
    else:
        text = "Running"
    if last and last.terminated:
        text += f", last exit {last.terminated.reason} (code {last.terminated.exit_code})"
    return text


def pod_status(pod: client.V1Pod) -> str:
    """Short status like kubectl shows. Falls back to the scheduling problem for Pending pods."""
    for status in pod.status.container_statuses or []:
        if status.state and status.state.waiting and status.state.waiting.reason:
            return status.state.waiting.reason
    for condition in pod.status.conditions or []:
        if condition.type == "PodScheduled" and condition.status == "False":
            return f"Pending ({condition.reason})"
    return pod.status.phase or "Unknown"


def pod_row(pod: client.V1Pod) -> str:
    statuses = pod.status.container_statuses or []
    ready = sum(1 for s in statuses if s.ready)
    restarts = sum(s.restart_count for s in statuses)
    last_exit = ""
    for s in statuses:
        if s.last_state and s.last_state.terminated:
            last_exit = f" last_exit={s.last_state.terminated.reason}"
    age = format_age(pod.metadata.creation_timestamp)
    return (
        f"{pod.metadata.name}  ready={ready}/{len(pod.spec.containers)}  "
        f"status={pod_status(pod)}  restarts={restarts}{last_exit}  age={age}"
    )


def env_value_text(env_var: client.V1EnvVar) -> str:
    if env_var.value_from and env_var.value_from.secret_key_ref:
        secret = env_var.value_from.secret_key_ref
        return f"<from secret {secret.name}/{secret.key}>"
    if env_var.value_from and env_var.value_from.config_map_key_ref:
        config_map = env_var.value_from.config_map_key_ref
        return f"<from configmap {config_map.name}/{config_map.key}>"
    if is_secret_name(env_var.name):
        return "[REDACTED]"
    return env_var.value or ""


def container_settings(container: client.V1Container) -> dict[str, str]:
    """Flat view of what a container is configured with. Used for the summary and for diffs."""
    result = {f"{container.name}.image": container.image}
    for env_var in container.env or []:
        result[f"{container.name}.env.{env_var.name}"] = env_value_text(env_var)
    for source in container.env_from or []:
        ref = source.secret_ref or source.config_map_ref
        if ref:
            result[f"{container.name}.env_from.{ref.name}"] = "all keys"
    resources = container.resources
    for kind, values in (("requests", resources.requests), ("limits", resources.limits)):
        for name, value in (values or {}).items():
            result[f"{container.name}.{kind}.{name}"] = value
    for probe_name in ("readiness_probe", "liveness_probe"):
        probe = getattr(container, probe_name)
        if probe and probe.http_get:
            result[f"{container.name}.{probe_name}"] = f"GET {probe.http_get.path} :{probe.http_get.port}"
    return result


def settings_diff(old: dict[str, str], new: dict[str, str]) -> list[str]:
    lines = []
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) != new.get(key):
            lines.append(f"{key}: {old.get(key, '<unset>')} -> {new.get(key, '<unset>')}")
    return lines


def describe_pod_text(pod: client.V1Pod) -> str:
    lines = [
        f"Pod {pod.metadata.name}",
        f"Status: {pod_status(pod)}  Node: {pod.spec.node_name or '<none>'}  "
        f"Age: {format_age(pod.metadata.creation_timestamp)}",
    ]
    for condition in pod.status.conditions or []:
        if condition.status != "True":
            lines.append(f"Condition {condition.type}=False: {condition.reason} {condition.message or ''}")
    statuses = {s.name: s for s in pod.status.container_statuses or []}
    for container in pod.spec.containers:
        status = statuses.get(container.name)
        lines.append(f"Container {container.name}:")
        if status:
            lines.append(
                f"  state: {container_state_text(status)}  ready={status.ready}  "
                f"restarts={status.restart_count}"
            )
        for key, value in container_settings(container).items():
            lines.append(f"  {key.split('.', 1)[1]} = {value}")
    return "\n".join(lines)


def deployment_text(deployment: client.V1Deployment) -> str:
    spec, status = deployment.spec, deployment.status
    annotations = deployment.metadata.annotations or {}
    lines = [
        f"Deployment {deployment.metadata.name}",
        f"Replicas: desired={spec.replicas} ready={status.ready_replicas or 0} "
        f"available={status.available_replicas or 0} unavailable={status.unavailable_replicas or 0}",
        f"Revision: {annotations.get(REVISION, '?')}  "
        f"Change cause: {annotations.get('kubernetes.io/change-cause', '<none>')}",
        f"Strategy: {spec.strategy.type}",
    ]
    for condition in status.conditions or []:
        lines.append(f"Condition {condition.type}={condition.status}: {condition.message}")
    for container in spec.template.spec.containers:
        for key, value in container_settings(container).items():
            lines.append(f"  {key} = {value}")
    return "\n".join(lines)


def replica_set_settings(rs: client.V1ReplicaSet) -> dict[str, str]:
    settings: dict[str, str] = {}
    for container in rs.spec.template.spec.containers:
        settings.update(container_settings(container))
    return settings


def rollout_history_text(deployment_name: str, replica_sets: list[client.V1ReplicaSet]) -> str:
    """Recent revisions of a deployment, newest first, with what changed since the previous one."""
    owned = [
        rs
        for rs in replica_sets
        if any(ref.name == deployment_name for ref in rs.metadata.owner_references or [])
    ]
    owned.sort(key=lambda rs: int(rs.metadata.annotations.get(REVISION, 0)))
    recent = owned[-MAX_REVISIONS:]
    blocks = []
    for index, rs in enumerate(recent):
        annotations = rs.metadata.annotations
        block = [
            f"Revision {annotations.get(REVISION)}  "
            f"created {rs.metadata.creation_timestamp:%Y-%m-%d %H:%M:%S UTC} "
            f"({format_age(rs.metadata.creation_timestamp)} ago)  "
            f"replicas={rs.status.replicas} ready={rs.status.ready_replicas or 0}  "
            f"change-cause: {annotations.get('kubernetes.io/change-cause', '<none>')}"
        ]
        if index > 0:
            changes = settings_diff(replica_set_settings(recent[index - 1]), replica_set_settings(rs))
            block.extend(f"    changed {line}" for line in changes)
        blocks.append("\n".join(block))
    return "\n".join(reversed(blocks)) or f"No ReplicaSets found for {deployment_name}"


def event_line(event: client.CoreV1Event) -> str:
    obj = event.involved_object
    count = f" (x{event.count})" if event.count and event.count > 1 else ""
    when = event.last_timestamp or event.event_time or event.metadata.creation_timestamp
    return (
        f"{format_age(when)} ago  {event.type}  {event.reason}  {obj.kind}/{obj.name}: {event.message}{count}"
    )


# ---- tools the model can call ----


@tool
@returns_api_errors_as_text
def list_pods() -> str:
    """List all pods in the namespace with ready count, status, restarts and age."""
    pods = kube_clients()[0].list_namespaced_pod(namespace()).items
    return finish("\n".join(pod_row(pod) for pod in pods) or "No pods found")


@tool
@returns_api_errors_as_text
def describe_pod(pod_name: str) -> str:
    """Summarized description of one pod: state, last crash reason, env vars, resources, probes."""
    pod = kube_clients()[0].read_namespaced_pod(pod_name, namespace())
    return finish(describe_pod_text(pod))


@tool
@returns_api_errors_as_text
def get_pod_logs(pod_name: str, tail_lines: int = 100, previous: bool = False) -> str:
    """Last log lines of a pod (max 100). Set previous=true to read the logs of the crashed container."""
    lines = min(max(tail_lines, 1), MAX_LOG_LINES)
    logs = kube_clients()[0].read_namespaced_pod_log(
        pod_name, namespace(), tail_lines=lines, previous=previous
    )
    return finish(logs or "No log output", keep="end")


@tool
@returns_api_errors_as_text
def get_events(object_name: str = "") -> str:
    """Recent Kubernetes events in the namespace, newest first. Pass a pod or deployment name to filter."""
    events = kube_clients()[0].list_namespaced_event(namespace()).items
    if object_name:
        events = [e for e in events if object_name in e.involved_object.name]
    events.sort(key=lambda e: e.last_timestamp or e.event_time or e.metadata.creation_timestamp)
    lines = [event_line(e) for e in reversed(events[-MAX_EVENTS:])]
    return finish("\n".join(lines) or "No events found")


@tool
@returns_api_errors_as_text
def get_deployment(name: str) -> str:
    """Deployment status, current revision, change cause, containers, env vars and resource limits."""
    deployment = kube_clients()[1].read_namespaced_deployment(name, namespace())
    return finish(deployment_text(deployment))


@tool
@returns_api_errors_as_text
def rollout_history(deployment_name: str) -> str:
    """Revisions of a deployment with creation time and what changed (image, env, limits) between them."""
    replica_sets = kube_clients()[1].list_namespaced_replica_set(namespace()).items
    return finish(rollout_history_text(deployment_name, replica_sets))
