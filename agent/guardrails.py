"""Limits and cleaning applied to everything that flows between the cluster and the LLM."""

import re
from dataclasses import dataclass

from langchain_core.messages import AIMessage

SECRET_WORDS = r"(?:password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key|authorization|credential)"

# Order matters: URL credentials first, so the generic key=value rule does not split them.
_REDACTIONS = [
    (re.compile(r"(\w+://[^:/\s@]+:)[^@\s]+(@)"), r"\1[REDACTED]\2"),
    (re.compile(r"(?i)(bearer\s+)[a-z0-9._~+/=-]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "[REDACTED]"),
    (
        re.compile(rf"(?i)(\b[\w.-]*{SECRET_WORDS}[\w.-]*\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
        r"\1[REDACTED]",
    ),
]


def is_secret_name(name: str) -> bool:
    return re.search(SECRET_WORDS, name, re.IGNORECASE) is not None


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def truncate(text: str, max_chars: int, keep: str = "start") -> str:
    """Cut long text. Logs keep their end ("end"), because the latest lines matter most."""
    if len(text) <= max_chars:
        return text
    cut = len(text) - max_chars
    marker = f"[... {cut} characters cut ...]"
    if keep == "end":
        return f"{marker}\n{text[-max_chars:]}"
    return f"{text[:max_chars]}\n{marker}"


def clean_tool_output(text: str, max_chars: int, keep: str = "start") -> str:
    # Redact first, so a secret cannot survive by being split at the cut point.
    return truncate(redact(text), max_chars, keep)


@dataclass
class UsageTracker:
    """Counts tokens across all LLM calls of one incident."""

    max_tokens: int
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def add(self, message: AIMessage) -> None:
        # Servers that do not report usage count as zero. The iteration limit still applies.
        usage = message.usage_metadata
        if usage is None:
            return
        self.prompt_tokens += usage["input_tokens"]
        self.completion_tokens += usage["output_tokens"]

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def exhausted(self) -> bool:
        return self.total_tokens >= self.max_tokens

    def cost_usd(self, price_input_per_mtok: float, price_output_per_mtok: float) -> float:
        return (
            self.prompt_tokens * price_input_per_mtok + self.completion_tokens * price_output_per_mtok
        ) / 1_000_000
