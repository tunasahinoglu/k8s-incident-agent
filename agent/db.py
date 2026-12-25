"""Plain SQL with psycopg. One short connection per call keeps this simple; load is tiny."""

from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from agent.config import Settings, get_settings
from agent.guardrails import UsageTracker
from agent.schemas import (
    RCA,
    Alert,
    ApprovalDecision,
    ExecutionResult,
    TriageResult,
    VerificationResult,
)

SCHEMA_FILE = Path(__file__).with_name("schema.sql")
INCIDENT_COLUMNS = """*, EXTRACT(EPOCH FROM (rca_at - created_at)) AS rca_seconds"""


def vector_literal(values: list[float]) -> str:
    """Format a float list as a pgvector text literal like '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


def connect() -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(get_settings().database_url, row_factory=dict_row)


def init_schema() -> None:
    with connect() as conn:
        conn.execute(SCHEMA_FILE.read_text())


def create_incident(alert: Alert, settings: Settings) -> int | None:
    """Returns the new incident id, or None if an incident for this alert is already open."""
    with connect() as conn:
        row = conn.execute(
            """
            INSERT INTO incidents (fingerprint, alertname, service, namespace, severity,
                                   alert, provider, model)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (fingerprint) WHERE status NOT IN ('resolved', 'failed', 'rejected')
            DO NOTHING
            RETURNING id
            """,
            (
                alert.fingerprint,
                alert.name,
                alert.service,
                alert.namespace,
                alert.severity,
                Jsonb(alert.model_dump()),
                settings.llm_provider,
                settings.llm_model,
            ),
        ).fetchone()
    if row is None:
        return None
    incident_id = int(row["id"])
    with connect() as conn:
        conn.execute(
            "UPDATE incidents SET thread_id = %s WHERE id = %s",
            (f"incident-{incident_id}", incident_id),
        )
    return incident_id


def resolve_open_incidents(fingerprint: str) -> int:
    """Alertmanager says the alert is over. Closes incidents that are not actively remediating."""
    with connect() as conn:
        result = conn.execute(
            """
            UPDATE incidents SET status = 'resolved', resolved_at = COALESCE(resolved_at, now())
            WHERE fingerprint = %s AND status NOT IN ('resolved', 'failed', 'rejected', 'remediating')
            """,
            (fingerprint,),
        )
    return result.rowcount


def get_incident(incident_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        return conn.execute(
            f"SELECT {INCIDENT_COLUMNS} FROM incidents WHERE id = %s", (incident_id,)
        ).fetchone()


def list_incidents(limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        return conn.execute(
            f"SELECT {INCIDENT_COLUMNS} FROM incidents ORDER BY id DESC LIMIT %s", (limit,)
        ).fetchall()


def set_status(incident_id: int, status: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE incidents
            SET status = %s,
                resolved_at = CASE WHEN %s = 'resolved' THEN now() ELSE resolved_at END
            WHERE id = %s
            """,
            (status, status, incident_id),
        )


def save_triage(incident_id: int, triage: TriageResult) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE incidents SET triage = %s WHERE id = %s",
            (Jsonb(triage.model_dump(mode="json")), incident_id),
        )


def add_tool_call(
    incident_id: int, step: int, tool: str, args: dict[str, Any], output: str, duration_ms: int
) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO tool_calls (incident_id, step, tool, args, output, duration_ms)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (incident_id, step, tool, Jsonb(args), output, duration_ms),
        )


def list_tool_calls(incident_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM tool_calls WHERE incident_id = %s ORDER BY step", (incident_id,)
        ).fetchall()


def save_rca(incident_id: int, rca: RCA, usage: UsageTracker, cost_usd: float, iterations: int) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE incidents
            SET rca = %s, rca_at = now(), iterations = %s,
                prompt_tokens = %s, completion_tokens = %s, cost_usd = %s,
                status = CASE WHEN status = 'investigating' THEN 'awaiting_approval' ELSE status END
            WHERE id = %s
            """,
            (
                Jsonb(rca.model_dump(mode="json")),
                iterations,
                usage.prompt_tokens,
                usage.completion_tokens,
                cost_usd,
                incident_id,
            ),
        )


def save_approval(incident_id: int, decision: ApprovalDecision) -> None:
    next_status = "remediating" if decision.decision == "approve" else "rejected"
    with connect() as conn:
        conn.execute(
            "UPDATE incidents SET approval = %s, status = %s WHERE id = %s",
            (Jsonb(decision.model_dump(mode="json")), next_status, incident_id),
        )


def save_remediation(incident_id: int, result: ExecutionResult) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE incidents SET remediation = %s WHERE id = %s",
            (Jsonb(result.model_dump(mode="json")), incident_id),
        )


def save_verification(incident_id: int, result: VerificationResult) -> None:
    next_status = "resolved" if result.recovered else "failed"
    with connect() as conn:
        conn.execute(
            """
            UPDATE incidents
            SET verification = %s,
                status = %s,
                resolved_at = CASE WHEN %s = 'resolved' THEN now() ELSE resolved_at END,
                error = CASE WHEN %s = 'failed' THEN %s ELSE error END
            WHERE id = %s
            """,
            (
                Jsonb(result.model_dump(mode="json")),
                next_status,
                next_status,
                next_status,
                result.summary,
                incident_id,
            ),
        )


def save_postmortem(incident_id: int, markdown: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE incidents SET postmortem = %s WHERE id = %s",
            (markdown, incident_id),
        )


def mark_failed(incident_id: int, error: str, usage: UsageTracker, cost_usd: float) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE incidents
            SET status = 'failed', error = %s,
                prompt_tokens = %s, completion_tokens = %s, cost_usd = %s
            WHERE id = %s
            """,
            (error, usage.prompt_tokens, usage.completion_tokens, cost_usd, incident_id),
        )


# ---- pgvector RAG storage ----


def replace_runbook_chunks(rows: list[tuple[str, str, str, list[float]]]) -> int:
    """Replace all runbook chunks atomically. Each row is (source, heading, content, embedding)."""
    with connect() as conn:
        conn.execute("TRUNCATE runbook_chunks RESTART IDENTITY")
        for source, heading, content, embedding in rows:
            conn.execute(
                """
                INSERT INTO runbook_chunks (source, heading, content, embedding)
                VALUES (%s, %s, %s, %s::vector)
                """,
                (source, heading, content, vector_literal(embedding)),
            )
    return len(rows)


def search_runbook_chunks(query_embedding: list[float], limit: int = 3) -> list[dict[str, Any]]:
    with connect() as conn:
        return conn.execute(
            """
            SELECT source, heading, content,
                   1 - (embedding <=> %s::vector) AS similarity
            FROM runbook_chunks
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            (vector_literal(query_embedding), vector_literal(query_embedding), limit),
        ).fetchall()


def save_past_incident(
    incident_id: int,
    service: str,
    alertname: str,
    category: str,
    summary: str,
    root_cause: str,
    action_taken: str,
    embedding: list[float],
) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO past_incidents
                (incident_id, service, alertname, category, summary, root_cause, action_taken, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
            ON CONFLICT (incident_id) DO UPDATE SET
                summary = EXCLUDED.summary,
                root_cause = EXCLUDED.root_cause,
                action_taken = EXCLUDED.action_taken,
                embedding = EXCLUDED.embedding
            """,
            (
                incident_id,
                service,
                alertname,
                category,
                summary,
                root_cause,
                action_taken,
                vector_literal(embedding),
            ),
        )


def search_past_incidents(
    query_embedding: list[float], limit: int = 3, exclude_id: int | None = None
) -> list[dict[str, Any]]:
    with connect() as conn:
        return conn.execute(
            """
            SELECT incident_id, service, alertname, category, summary, root_cause, action_taken,
                   1 - (embedding <=> %s::vector) AS similarity
            FROM past_incidents
            WHERE (%s::int IS NULL OR incident_id <> %s)
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            (
                vector_literal(query_embedding),
                exclude_id,
                exclude_id,
                vector_literal(query_embedding),
                limit,
            ),
        ).fetchall()
