from datetime import UTC, datetime, timedelta

from kubernetes import client

from agent.tools import k8s

NOW = datetime.now(UTC)


def make_container(name="payment", image="demo-app:0.1.0", env=None, memory_limit="128Mi"):
    return client.V1Container(
        name=name,
        image=image,
        env=env or [],
        resources=client.V1ResourceRequirements(requests={"memory": "64Mi"}, limits={"memory": memory_limit}),
        readiness_probe=client.V1Probe(http_get=client.V1HTTPGetAction(path="/readyz", port="http")),
    )


def make_pod(name="payment-abc", container_status=None, phase="Running", conditions=None):
    return client.V1Pod(
        metadata=client.V1ObjectMeta(name=name, creation_timestamp=NOW - timedelta(minutes=10)),
        spec=client.V1PodSpec(
            containers=[make_container(env=[client.V1EnvVar(name="MEMORY_BALLAST_MB", value="200")])],
            node_name="node-1",
        ),
        status=client.V1PodStatus(
            phase=phase,
            container_statuses=[container_status] if container_status else [],
            conditions=conditions or [],
        ),
    )


def crashing_status():
    return client.V1ContainerStatus(
        name="payment",
        image="demo-app:0.1.0",
        image_id="",
        ready=False,
        restart_count=5,
        state=client.V1ContainerState(waiting=client.V1ContainerStateWaiting(reason="CrashLoopBackOff")),
        last_state=client.V1ContainerState(
            terminated=client.V1ContainerStateTerminated(reason="OOMKilled", exit_code=137)
        ),
    )


def test_pod_row_shows_crash_loop_and_last_exit_reason():
    row = k8s.pod_row(make_pod(container_status=crashing_status()))
    assert "status=CrashLoopBackOff" in row
    assert "restarts=5" in row
    assert "last_exit=OOMKilled" in row
    assert "ready=0/1" in row


def test_pod_status_for_unschedulable_pod():
    condition = client.V1PodCondition(type="PodScheduled", status="False", reason="Unschedulable")
    pod = make_pod(phase="Pending", conditions=[condition])
    assert k8s.pod_status(pod) == "Pending (Unschedulable)"


def test_describe_pod_text_includes_state_env_and_limits():
    text = k8s.describe_pod_text(make_pod(container_status=crashing_status()))
    assert "CrashLoopBackOff, last exit OOMKilled (code 137)" in text
    assert "env.MEMORY_BALLAST_MB = 200" in text
    assert "limits.memory = 128Mi" in text
    assert "readiness_probe = GET /readyz" in text


def test_env_values_from_secrets_are_not_shown():
    from_secret = client.V1EnvVar(
        name="PAYMENT_API_KEY",
        value_from=client.V1EnvVarSource(
            secret_key_ref=client.V1SecretKeySelector(name="payment-secrets", key="PAYMENT_API_KEY")
        ),
    )
    literal_secret = client.V1EnvVar(name="DB_PASSWORD", value="hunter2")
    assert k8s.env_value_text(from_secret) == "<from secret payment-secrets/PAYMENT_API_KEY>"
    assert k8s.env_value_text(literal_secret) == "[REDACTED]"


def test_settings_diff_shows_changed_added_and_removed_keys():
    old = {"a.image": "demo:1", "a.env.X": "0", "a.env.OLD": "1"}
    new = {"a.image": "demo:1", "a.env.X": "200", "a.env.NEW": "2"}
    assert k8s.settings_diff(old, new) == [
        "a.env.NEW: <unset> -> 2",
        "a.env.OLD: 1 -> <unset>",
        "a.env.X: 0 -> 200",
    ]


def make_replica_set(revision, ballast, created_minutes_ago, owner="payment", cause=None):
    annotations = {"deployment.kubernetes.io/revision": str(revision)}
    if cause:
        annotations["kubernetes.io/change-cause"] = cause
    container = make_container(env=[client.V1EnvVar(name="MEMORY_BALLAST_MB", value=ballast)])
    return client.V1ReplicaSet(
        metadata=client.V1ObjectMeta(
            name=f"{owner}-rs{revision}",
            annotations=annotations,
            creation_timestamp=NOW - timedelta(minutes=created_minutes_ago),
            owner_references=[
                client.V1OwnerReference(api_version="apps/v1", kind="Deployment", name=owner, uid="u")
            ],
        ),
        spec=client.V1ReplicaSetSpec(
            selector=client.V1LabelSelector(),
            template=client.V1PodTemplateSpec(spec=client.V1PodSpec(containers=[container])),
        ),
        status=client.V1ReplicaSetStatus(replicas=1, ready_replicas=1),
    )


def test_rollout_history_lists_newest_first_with_changes():
    replica_sets = [
        make_replica_set(1, "0", 60),
        make_replica_set(2, "200", 5, cause="payment 0.2.0: warm cache"),
        make_replica_set(1, "0", 5, owner="orders"),
    ]
    text = k8s.rollout_history_text("payment", replica_sets)
    assert text.index("Revision 2") < text.index("Revision 1")
    assert "changed payment.env.MEMORY_BALLAST_MB: 0 -> 200" in text
    assert "change-cause: payment 0.2.0: warm cache" in text
    assert "orders" not in text


def test_rollout_history_for_unknown_deployment():
    assert "No ReplicaSets found" in k8s.rollout_history_text("nope", [])


def test_event_line():
    event = client.CoreV1Event(
        metadata=client.V1ObjectMeta(name="e", creation_timestamp=NOW),
        involved_object=client.V1ObjectReference(kind="Pod", name="payment-abc"),
        type="Warning",
        reason="BackOff",
        message="Back-off restarting failed container",
        count=7,
        last_timestamp=NOW - timedelta(seconds=30),
    )
    line = k8s.event_line(event)
    assert "Warning  BackOff  Pod/payment-abc" in line
    assert "(x7)" in line


def test_format_age():
    assert k8s.format_age(NOW - timedelta(seconds=45), NOW) == "45s"
    assert k8s.format_age(NOW - timedelta(minutes=10), NOW) == "10m"
    assert k8s.format_age(NOW - timedelta(hours=5), NOW) == "5h"
    assert k8s.format_age(NOW - timedelta(days=3), NOW) == "3d"
