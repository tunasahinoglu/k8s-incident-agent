"""Local embeddings via LM Studio (or any OpenAI-compatible /v1/embeddings endpoint)."""

import httpx

from agent.config import get_settings


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    settings = get_settings()
    response = httpx.post(
        f"{settings.embedding_base_url.rstrip('/')}/embeddings",
        headers={"Authorization": f"Bearer {settings.embedding_api_key}"},
        json={"model": settings.embedding_model, "input": texts},
        timeout=30.0,
    )
    response.raise_for_status()
    items = sorted(response.json()["data"], key=lambda item: item["index"])
    return [item["embedding"] for item in items]


def embed_text(text: str) -> list[float]:
    return embed_texts([text])[0]
