from datetime import UTC, datetime

from fastapi.testclient import TestClient

from api import main


def firing(alertname="PodRestartingFrequently", service="payment", namespace="demo"):
    labels = {"alertname": alertname, "service": service, "severity": "warning"}
    if namespace:
        labels["namespace"] = namespace
    return {
        "status": "firing",
        "labels": labels,
        "annotations": {"summary": "s", "description": "d"},
        "startsAt": "2026-12-17T18:47:43Z",
    }


def patch_storage(monkeypatch, existing_fingerprints=()):
    created, started, resolved = [], [], []

    def create_incident(alert, settings):
        if alert.fingerprint in existing_fingerprints or alert.fingerprint in created:
            return None
        created.append(alert.fingerprint)
        return len(created)

    monkeypatch.setattr(main.db, "create_incident", create_incident)
    monkeypatch.setattr(main.db, "resolve_open_incidents", lambda fp: resolved.append(fp) or 1)
    monkeypatch.setattr(main, "run_investigation", started.append)
    return created, started, resolved


def test_webhook_creates_incident_and_starts_investigation(monkeypatch):
    created, started, _ = patch_storage(monkeypatch)
    response = TestClient(main.app).post("/webhook/alertmanager", json={"alerts": [firing()]})
    assert response.json() == {"created": [1], "duplicates": 0, "resolved": 0}
    assert created == ["PodRestartingFrequently/payment"]
    assert started == [1]


def test_webhook_counts_duplicates_and_does_not_investigate_them(monkeypatch):
    _, started, _ = patch_storage(monkeypatch, existing_fingerprints={"PodRestartingFrequently/payment"})
    response = TestClient(main.app).post("/webhook/alertmanager", json={"alerts": [firing()]})
    assert response.json()["duplicates"] == 1
    assert started == []


def test_webhook_ignores_alerts_outside_the_target_namespace(monkeypatch):
    created, _, _ = patch_storage(monkeypatch)
    alerts = [firing(namespace="other"), firing(alertname="Watchdog", namespace="")]
    response = TestClient(main.app).post("/webhook/alertmanager", json={"alerts": alerts})
    assert response.json()["created"] == []
    assert created == []


def test_webhook_resolves_incident_when_alert_resolves(monkeypatch):
    _, started, resolved = patch_storage(monkeypatch)
    alert = firing() | {"status": "resolved"}
    response = TestClient(main.app).post("/webhook/alertmanager", json={"alerts": [alert]})
    assert response.json()["resolved"] == 1
    assert resolved == ["PodRestartingFrequently/payment"]
    assert started == []


def fake_incident(**overrides):
    incident = {
        "id": 1,
        "alertname": "PodRestartingFrequently",
        "service": "payment",
        "severity": "warning",
        "status": "awaiting_approval",
        "alert": {"summary": "payment is restarting", "description": "d"},
        "triage": {"problem_type": "pod_crash", "target_service": "payment", "initial_focus": "check pods"},
        "rca": {
            "summary": "payment is OOMKilled",
            "root_cause_category": "resource_limit_exceeded",
            "root_cause_explanation": "too much memory",
            "confidence": "high",
            "evidence": [{"observation": "exit 137", "tool_call": 1}],
            "suspected_change": None,
            "blast_radius": "checkout",
            "recommended_actions": [
                {"action": "rollback_deployment", "deployment": "payment", "reason": "r"}
            ],
            "next_checks": [],
        },
        "approval": None,
        "remediation": None,
        "verification": None,
        "postmortem": None,
        "error": None,
        "provider": "lmstudio",
        "model": "qwen",
        "iterations": 3,
        "prompt_tokens": 1000,
        "completion_tokens": 200,
        "cost_usd": 0,
        "created_at": datetime(2026, 12, 17, 18, 47, tzinfo=UTC),
        "rca_seconds": 42.0,
    }
    return incident | overrides


def test_incident_body_shows_approve_buttons_and_escapes_logs():
    template = main.templates.get_template("_incident_body.html")
    tool_calls = [
        {
            "step": 1,
            "tool": "get_pod_logs",
            "args": {"pod_name": "p"},
            "output": "<script>alert('x')</script>",
            "duration_ms": 12,
        }
    ]
    html = template.render(
        incident=fake_incident(),
        tool_calls=tool_calls,
        executable_actions=main.EXECUTABLE_ACTION_NAMES,
    )
    assert "payment is OOMKilled" in html
    assert "resource_limit_exceeded" in html
    assert "/incidents/1/approve" in html
    assert "/incidents/1/reject" in html
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html


def test_approve_and_reject_endpoints(monkeypatch):
    resumed = []
    monkeypatch.setattr(main.db, "get_incident", lambda i: fake_incident(id=i))
    monkeypatch.setattr(main.db, "save_approval", lambda *a: None)
    monkeypatch.setattr(
        main, "resume_after_approval", lambda i, d: resumed.append((i, d.decision, d.comment))
    )

    client = TestClient(main.app)
    resp = client.post(
        "/incidents/1/approve",
        data={"action_index": "0", "comment": "approved"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resumed == [(1, "approve", "approved")]

    monkeypatch.setattr(main.db, "get_incident", lambda i: fake_incident(id=i, status="resolved"))
    conflict = client.post("/incidents/1/reject", data={"comment": "too late"})
    assert conflict.status_code == 409
