"""All settings come from environment variables, so switching model or provider needs no code change."""

import os
from dataclasses import dataclass
from functools import lru_cache


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value


def _optional_float(name: str) -> float | None:
    value = os.environ.get(name, "").strip()
    return float(value) if value else None


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Settings:
    # LLM (any OpenAI-compatible endpoint: LM Studio or OpenAI)
    llm_provider: str
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    # None means "do not send it". Some OpenAI models reject a custom temperature.
    llm_temperature: float | None
    llm_timeout_seconds: float
    # Dollars per million tokens. 0 for local models.
    llm_price_input_per_mtok: float
    llm_price_output_per_mtok: float

    # Embeddings (local LM Studio by default, so RAG costs nothing even during OpenAI runs)
    embedding_base_url: str
    embedding_model: str
    embedding_api_key: str

    # Per-incident limits
    max_iterations: int
    max_tokens_per_incident: int
    tool_output_max_chars: int

    # Where things are
    database_url: str
    prometheus_url: str
    kube_context: str
    target_namespace: str
    argocd_namespace: str
    argocd_app_name: str

    # Scoped RBAC ServiceAccounts (separate read-only vs narrow write)
    reader_service_account: str
    executor_service_account: str
    use_scoped_rbac: bool

    # Verifier timings
    verify_wait_seconds: int
    verify_timeout_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            llm_provider=os.environ.get("LLM_PROVIDER", "lmstudio"),
            llm_base_url=os.environ.get("LLM_BASE_URL", "http://localhost:1234/v1"),
            llm_model=_required("LLM_MODEL"),
            llm_api_key=os.environ.get("LLM_API_KEY", "lm-studio"),
            llm_temperature=_optional_float("LLM_TEMPERATURE"),
            llm_timeout_seconds=float(os.environ.get("LLM_TIMEOUT_SECONDS", "300")),
            llm_price_input_per_mtok=float(os.environ.get("LLM_PRICE_INPUT_PER_MTOK", "0")),
            llm_price_output_per_mtok=float(os.environ.get("LLM_PRICE_OUTPUT_PER_MTOK", "0")),
            embedding_base_url=os.environ.get("EMBEDDING_BASE_URL", "http://localhost:1234/v1"),
            embedding_model=os.environ.get("EMBEDDING_MODEL", "text-embedding-nomic-embed-text-v1.5"),
            embedding_api_key=os.environ.get("EMBEDDING_API_KEY", "lm-studio"),
            max_iterations=int(os.environ.get("MAX_ITERATIONS", "8")),
            max_tokens_per_incident=int(os.environ.get("MAX_TOKENS_PER_INCIDENT", "60000")),
            tool_output_max_chars=int(os.environ.get("TOOL_OUTPUT_MAX_CHARS", "4000")),
            database_url=os.environ.get(
                "DATABASE_URL", "postgresql://agent:agent-dev-password@localhost:5432/incidents"
            ),
            prometheus_url=os.environ.get("PROMETHEUS_URL", "http://localhost:9090"),
            # Pinned so a read-only investigation can never touch another cluster.
            kube_context=os.environ.get("KUBE_CONTEXT", "kind-incident-lab"),
            target_namespace=os.environ.get("TARGET_NAMESPACE", "demo"),
            argocd_namespace=os.environ.get("ARGOCD_NAMESPACE", "argocd"),
            argocd_app_name=os.environ.get("ARGOCD_APP_NAME", "demo-app"),
            reader_service_account=os.environ.get("READER_SERVICE_ACCOUNT", "incident-agent-reader"),
            executor_service_account=os.environ.get("EXECUTOR_SERVICE_ACCOUNT", "incident-agent-executor"),
            use_scoped_rbac=_bool("USE_SCOPED_RBAC", True),
            verify_wait_seconds=int(os.environ.get("VERIFY_WAIT_SECONDS", "15")),
            verify_timeout_seconds=int(os.environ.get("VERIFY_TIMEOUT_SECONDS", "90")),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
