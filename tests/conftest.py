import pytest

from agent.config import get_settings


@pytest.fixture(autouse=True)
def settings_env(monkeypatch):
    """Every test gets the same small config and a fresh settings cache."""
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("TARGET_NAMESPACE", "demo")
    monkeypatch.setenv("TOOL_OUTPUT_MAX_CHARS", "4000")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
