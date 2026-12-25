import pytest
from kubernetes import client

from agent import executor
from agent.schemas import ActionType, RecommendedAction


def test_validate_deployment_name():
    assert executor.validate_deployment_name("payment") == "payment"
    assert executor.validate_deployment_name("orders-db") == "orders-db"
    for bad in ("", "UPPER", "demo/payment", "../etc", "a_b"):
        with pytest.raises(ValueError):
            executor.validate_deployment_name(bad)


def test_validate_replicas():
    assert executor.validate_replicas(1) == 1
    assert executor.validate_replicas(5) == 5
    for bad in (None, 0, -1, 6, 100):
        with pytest.raises(ValueError):
            executor.validate_replicas(bad)


def test_validate_memory_limit():
    assert executor.validate_memory_limit("256Mi") == "256Mi"
    assert executor.validate_memory_limit("1Gi") == "1Gi"
    for bad in ("16Mi", "2Gi", "500M", "unlimited"):
        with pytest.raises(ValueError):
            executor.validate_memory_limit(bad)


def test_validate_cpu_limit():
    assert executor.validate_cpu_limit("500m") == "500m"
    assert executor.validate_cpu_limit("1") == "1"
    assert executor.validate_cpu_limit("1.5") == "1.5"
    for bad in ("10m", "4", "3000m", "fast"):
        with pytest.raises(ValueError):
            executor.validate_cpu_limit(bad)


def _rs(name: str, owner: str, rev: int) -> client.V1ReplicaSet:
    return client.V1ReplicaSet(
        metadata=client.V1ObjectMeta(
            name=name,
            annotations={executor.REVISION_ANNOTATION: str(rev)},
            owner_references=[
                client.V1OwnerReference(api_version="apps/v1", kind="Deployment", name=owner, uid="u")
            ],
        ),
        spec=client.V1ReplicaSetSpec(selector=client.V1LabelSelector()),
    )


def test_pick_rollback_replicaset():
    rss = [_rs("p-1", "payment", 1), _rs("p-2", "payment", 2), _rs("o-1", "orders", 1)]
    rev, rs = executor.pick_rollback_replicaset("payment", current_revision=2, replica_sets=rss)
    assert rev == 1
    assert rs.metadata.name == "p-1"

    with pytest.raises(ValueError, match="no older revision"):
        executor.pick_rollback_replicaset(
            "payment", current_revision=1, replica_sets=[_rs("p-1", "payment", 1)]
        )


def test_execute_action_blocks_non_executable_action():
    action = RecommendedAction(
        action=ActionType.manual_investigation,
        deployment="payment",
        reason="Missing secret cannot be auto-created.",
    )
    result = executor.execute_action(action)
    assert not result.ok
    assert "not executable" in result.summary
