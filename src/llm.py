"""Common contract for a real model and a deterministic test double."""

from typing import Protocol


class LLMError(RuntimeError):
    """The model is unavailable or did not return usable text."""


class LLMClient(Protocol):
    def to_sql(self, question: str, schema: str) -> str:
        """Return one SQL candidate. The caller must validate it before execution."""
        ...
