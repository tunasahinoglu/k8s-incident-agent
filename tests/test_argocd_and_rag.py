from agent.tools.argocd import format_argocd_history
from agent.tools.rag import chunk_markdown, format_past_incident_hits, format_runbook_hits


def test_format_argocd_history_lists_newest_first():
    app = {
        "metadata": {"name": "demo-app"},
        "status": {
            "sync": {"status": "Synced", "revision": "abcdef1234567890"},
            "health": {"status": "Healthy"},
            "operationState": {"phase": "Succeeded", "finishedAt": "2026-12-17T18:00:00Z", "message": "ok"},
            "history": [
                {
                    "id": 1,
                    "revision": "1111111111aaaa",
                    "deployedAt": "2026-12-17T17:00:00Z",
                    "source": {"path": "deploy/helm/demo-app"},
                },
                {
                    "id": 2,
                    "revision": "2222222222bbbb",
                    "deployedAt": "2026-12-17T18:00:00Z",
                    "source": {"path": "deploy/helm/demo-app"},
                },
            ],
        },
    }
    text = format_argocd_history(app)
    assert "Sync: Synced (revision abcdef1234)" in text
    assert text.index("id=2") < text.index("id=1")
    assert "2222222222" in text


def test_format_argocd_history_without_history():
    text = format_argocd_history({"metadata": {"name": "demo-app"}, "status": {}})
    assert "none recorded" in text


def test_chunk_markdown_splits_by_h2():
    md = "# Runbook: OOM\n\nIntro line.\n\n## Symptoms\n- OOMKilled\n\n## Remediation\n- Rollback\n"
    chunks = chunk_markdown("oom.md", md)
    assert len(chunks) == 3
    assert chunks[0] == ("oom.md", "Runbook: OOM / Overview", "Intro line.")
    assert chunks[1] == ("oom.md", "Runbook: OOM / Symptoms", "- OOMKilled")
    assert chunks[2] == ("oom.md", "Runbook: OOM / Remediation", "- Rollback")


def test_format_rag_empty_and_non_empty():
    assert "No matching runbooks" in format_runbook_hits([])
    hits = [{"source": "oom.md", "heading": "OOM / Fix", "content": "Rollback", "similarity": 0.91}]
    assert "oom.md" in format_runbook_hits(hits)

    assert "No similar past incidents" in format_past_incident_hits([])
    past = [
        {
            "incident_id": 7,
            "service": "payment",
            "alertname": "PodRestartingFrequently",
            "category": "resource_limit_exceeded",
            "summary": "OOM",
            "root_cause": "200 MB cache",
            "action_taken": "Rolled back",
            "similarity": 0.88,
        }
    ]
    assert "Incident #7" in format_past_incident_hits(past)
