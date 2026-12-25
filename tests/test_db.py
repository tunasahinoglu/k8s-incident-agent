"""Needs a real Postgres. Skipped unless TEST_DATABASE_URL points at a throwaway database.

Example: TEST_DATABASE_URL=postgresql://agent:agent-dev-password@localhost:5432/incidents make test
"""

import os

import pytest

from agent import db
from agent.config import Settings, get_settings
from agent.schemas import Alert

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)


@pytest.fixture
def database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    get_settings.cache_clear()
    db.init_schema()
    with db.connect() as conn:
        conn.execute("TRUNCATE incidents CASCADE")
    return get_settings()


def make_alert(service="payment") -> Alert:
    return Alert(
        name="PodRestartingFrequently",
        service=service,
        namespace="demo",
        severity="warning",
        summary="s",
        description="d",
        starts_at="2026-12-17T18:47:43Z",
        labels={},
    )


def test_second_alert_with_same_fingerprint_is_a_duplicate(database: Settings):
    first = db.create_incident(make_alert(), database)
    second = db.create_incident(make_alert(), database)
    other_service = db.create_incident(make_alert("orders"), database)
    assert first is not None
    assert second is None
    assert other_service is not None


def test_resolving_allows_a_new_incident(database: Settings):
    first = db.create_incident(make_alert(), database)
    assert db.resolve_open_incidents("PodRestartingFrequently/payment") == 1
    again = db.create_incident(make_alert(), database)
    assert again is not None and again != first
