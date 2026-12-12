"""Deterministic fake provider for unit tests and offline UI work.

It is NOT used to produce demo or evaluation results: those always use the real
model. Tests script it with a list of responses or a function of the turns.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import LLMResponse, ToolCall, ToolSpec, Turn, Usage

Script = Callable[[str, list[Turn], list[ToolSpec] | None], LLMResponse | dict[str, Any]]


def _coerce(item: LLMResponse | dict[str, Any], model: str) -> LLMResponse:
    if isinstance(item, LLMResponse):
        return item
    return LLMResponse(
        text=item.get("text", ""),
        tool_calls=[ToolCall(name=c["name"], args=c.get("args", {})) for c in item.get("tool_calls", [])],
        usage=Usage(tokens_in=item.get("tokens_in", 100), tokens_out=item.get("tokens_out", 20)),
        model=model,
        latency_ms=1,
    )


class FakeProvider:
    name = "fake"

    def __init__(self, responses: list[LLMResponse | dict[str, Any]] | None = None, script: Script | None = None):
        self._queue = list(responses or [])
        self._script = script
        self.calls: list[dict[str, Any]] = []

    def push(self, *items: LLMResponse | dict[str, Any]) -> None:
        self._queue.extend(items)

    def generate(self, *, model: str, system: str, turns: list[Turn], tools: list[ToolSpec] | None = None,
                 response_schema: dict[str, Any] | None = None, temperature: float = 0.2,
                 max_output_tokens: int = 4096) -> LLMResponse:
        self.calls.append({"model": model, "system": system, "turns": turns, "tools": tools,
                           "response_schema": response_schema})
        if self._script:
            return _coerce(self._script(system, turns, tools), model)
        if self._queue:
            return _coerce(self._queue.pop(0), model)
        return _coerce({"text": "(fake provider: no scripted response left)"}, model)
