"""LLM clients. The rest of the app only sees the `LLMClient` protocol.

OllamaClient talks to a local Ollama server, so candidate text never leaves the machine.
FakeLLMClient returns scripted replies so tests never call a real model.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.errors import LLMUnavailableError

log = logging.getLogger(__name__)


class LLMClient(Protocol):
    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> str:
        """Return the model's raw reply, asked to follow the JSON `schema`."""
        ...


class OllamaClient:
    def __init__(self, host: str, model: str, timeout_s: float = 120.0) -> None:
        from ollama import Client

        self.model = model
        self._client = Client(host=host, timeout=timeout_s)

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> str:
        try:
            response = self._client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                format=schema,  # Ollama constrains the reply to this JSON schema
                options={"temperature": 0},  # same answer in, same score out
            )
        except Exception as exc:  # connection refused, model missing, timeout, ...
            raise LLMUnavailableError(
                f"Ollama call failed ({type(exc).__name__}). Is `ollama serve` running "
                f"and is model {self.model!r} pulled?"
            ) from exc
        content = response.message.content or ""
        log.info("ollama reply: %d chars", len(content))
        return content


Reply = str | Exception | Callable[[str, str, dict[str, Any]], str]


@dataclass
class FakeLLMClient:
    """Plays back `replies` in order. Each item is a string, an exception to raise, or a
    function (system, user, schema) -> str. Every call is recorded in `calls`."""

    replies: Sequence[Reply]
    calls: list[dict[str, Any]] = field(default_factory=list)

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> str:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if len(self.calls) > len(self.replies):
            raise AssertionError(f"FakeLLMClient got call {len(self.calls)} with no reply")
        reply = self.replies[len(self.calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(system, user, schema)
        return reply
