"""Provider-agnostic LLM types.

The agent loop only talks to these types, never to a vendor SDK, so the model can
be swapped (Gemini today, anything else tomorrow) and tests can use a fake.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (object)


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    id: str = ""


@dataclass
class ToolResult:
    name: str
    content: dict[str, Any]
    id: str = ""


@dataclass
class Turn:
    """One entry of the conversation sent to the model."""

    role: Literal["user", "model", "tool"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    # Provider-native payload (e.g. Gemini Content with thought signatures) so a
    # model turn can be replayed verbatim inside the same run.
    raw: Any = None


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    cached_in: int = 0


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    model: str
    latency_ms: int
    raw_turn: Any = None  # provider-native model turn, for replay
    finish_reason: str = ""


class LLMError(RuntimeError):
    """Raised after retries are exhausted or the circuit is open."""


class LLMProvider(Protocol):
    name: str

    def generate(
        self,
        *,
        model: str,
        system: str,
        turns: list[Turn],
        tools: list[ToolSpec] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
        max_output_tokens: int = 4096,
    ) -> LLMResponse: ...
