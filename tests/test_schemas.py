import pytest
from pydantic import ValidationError

from agent.rca import drop_invalid_citations
from agent.schemas import RCA, Alert, RootCauseCategory


def make_rca(**overrides) -> dict:
    data = {
        "summary": "payment is OOMKilled",
        "root_cause_category": "resource_limit_exceeded",
        "root_cause_explanation": "New version allocates more than the limit.",
        "confidence": "high",
        "evidence": [{"observation": "Last exit OOMKilled", "tool_call": 2}],
        "suspected_change": "revision 2",
        "blast_radius": "checkout requests",
        "recommended_actions": [
            {
                "action": "rollback_deployment",
                "deployment": "payment",
                "reason": "restore revision 1",
            }
        ],
        "next_checks": [],
    }
    return data | overrides


def test_rca_accepts_valid_data():
    rca = RCA(**make_rca())
    assert rca.root_cause_category == RootCauseCategory.resource_limit_exceeded


def test_rca_rejects_unknown_category():
    with pytest.raises(ValidationError):
        RCA(**make_rca(root_cause_category="cosmic_rays"))


def test_rca_rejects_action_outside_the_allowlist():
    bad_action = {"action": "delete_namespace", "deployment": None, "reason": "no"}
    with pytest.raises(ValidationError):
        RCA(**make_rca(recommended_actions=[bad_action]))


def test_drop_invalid_citations_keeps_real_calls_and_removes_made_up_ones():
    evidence = [
        {"observation": "real", "tool_call": 2},
        {"observation": "made up", "tool_call": 9},
        {"observation": "zero", "tool_call": 0},
        {"observation": "none", "tool_call": None},
    ]
    rca = drop_invalid_citations(RCA(**make_rca(evidence=evidence)), tool_call_count=3)
    assert [item.tool_call for item in rca.evidence] == [2, None, None, None]


def test_alert_from_alertmanager():
    raw = {
        "status": "firing",
        "labels": {
            "alertname": "PodRestartingFrequently",
            "service": "payment",
            "namespace": "demo",
            "severity": "warning",
        },
        "annotations": {"summary": "payment is restarting frequently", "description": "details"},
        "startsAt": "2026-12-17T18:47:43Z",
    }
    alert = Alert.from_alertmanager(raw)
    assert alert.fingerprint == "PodRestartingFrequently/payment"
    assert alert.namespace == "demo"
    assert alert.summary == "payment is restarting frequently"


def test_alert_without_service_label_falls_back():
    alert = Alert.from_alertmanager({"labels": {"alertname": "X", "deployment": "orders"}})
    assert alert.service == "orders"
    assert alert.namespace == ""
