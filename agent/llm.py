from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from agent.config import Settings


def make_llm(settings: Settings) -> ChatOpenAI:
    """One client for every provider: LM Studio and OpenAI both speak the OpenAI API."""
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=SecretStr(settings.llm_api_key),
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds,
        max_retries=1,
    )
