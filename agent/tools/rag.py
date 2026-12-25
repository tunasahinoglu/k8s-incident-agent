"""Runbook and past-incident search backed by pgvector, plus the runbook seeder.

Run `python -m agent.tools.rag` (or `make seed-runbooks`) to index runbooks/*.md.
"""

from pathlib import Path

import httpx
import psycopg
from langchain_core.tools import tool

from agent import db
from agent.config import get_settings
from agent.embeddings import embed_text, embed_texts
from agent.guardrails import clean_tool_output

RUNBOOKS_DIR = Path(__file__).resolve().parents[2] / "runbooks"


def chunk_markdown(source: str, text: str) -> list[tuple[str, str, str]]:
    """Split a markdown file by '## ' headings into (source, heading, content) tuples."""
    title = source
    chunks: list[tuple[str, str, str]] = []
    heading = "Overview"
    body: list[str] = []

    def flush() -> None:
        content = "\n".join(body).strip()
        if content:
            chunks.append((source, f"{title} / {heading}", content))

    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            flush()
            heading = line[3:].strip()
            body = []
        else:
            body.append(line)
    flush()
    return chunks


def seed_runbooks(directory: Path = RUNBOOKS_DIR) -> int:
    files = sorted(directory.glob("*.md"))
    raw_chunks: list[tuple[str, str, str]] = []
    for path in files:
        raw_chunks.extend(chunk_markdown(path.name, path.read_text()))
    if not raw_chunks:
        return 0
    embeddings = embed_texts([f"{heading}\n\n{content}" for _, heading, content in raw_chunks])
    rows = [
        (source, heading, content, vector)
        for (source, heading, content), vector in zip(raw_chunks, embeddings, strict=True)
    ]
    db.init_schema()
    return db.replace_runbook_chunks(rows)


def format_runbook_hits(hits: list[dict]) -> str:
    if not hits:
        return "No matching runbooks found. Run `make seed-runbooks` if runbooks were not indexed."
    blocks = []
    for hit in hits:
        blocks.append(
            f"[{hit['source']} - {hit['heading']}] (score={hit['similarity']:.2f})\n{hit['content']}"
        )
    return "\n\n---\n\n".join(blocks)


def format_past_incident_hits(hits: list[dict]) -> str:
    if not hits:
        return "No similar past incidents recorded yet."
    lines = []
    for hit in hits:
        lines.append(
            f"Incident #{hit['incident_id']} ({hit['alertname']} / {hit['service']}, "
            f"category={hit['category']}, score={hit['similarity']:.2f})\n"
            f"  Summary: {hit['summary']}\n"
            f"  Root cause: {hit['root_cause']}\n"
            f"  Action taken: {hit['action_taken']}"
        )
    return "\n\n".join(lines)


@tool
def search_runbooks(query: str) -> str:
    """Search operational runbooks for diagnosis steps and safe remediations matching the symptoms."""
    settings = get_settings()
    try:
        vector = embed_text(query)
        hits = db.search_runbook_chunks(vector, limit=3)
    except (httpx.HTTPError, psycopg.Error) as exc:
        return f"Runbook search unavailable: {exc}. Continue with Kubernetes tools."
    return clean_tool_output(format_runbook_hits(hits), settings.tool_output_max_chars)


@tool
def search_past_incidents(query: str) -> str:
    """Search previously resolved incidents with similar symptoms, root causes and fixes."""
    settings = get_settings()
    try:
        vector = embed_text(query)
        hits = db.search_past_incidents(vector, limit=3)
    except (httpx.HTTPError, psycopg.Error) as exc:
        return f"Past incident search unavailable: {exc}. Continue with Kubernetes tools."
    return clean_tool_output(format_past_incident_hits(hits), settings.tool_output_max_chars)


if __name__ == "__main__":
    count = seed_runbooks()
    print(f"seeded {count} runbook chunks from {RUNBOOKS_DIR}")
