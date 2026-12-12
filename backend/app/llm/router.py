"""Model routing, cost accounting, retries and a circuit breaker.

Tiers keep cost down: cheap work (summaries, fact extraction, duplicate checks) goes
to the cheap model, the agent loop to the default model, and only hard reasoning
(root cause after a failed fix, eval judging) to the strong model.
"""
from __future__ import annotations

import json
import random
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from ..config import get_settings
from .base import LLMError, LLMProvider, LLMResponse, ToolSpec, Turn

Tier = Literal["cheap", "agent", "strong"]

# USD per 1M tokens (paid tier, standard). Source: ai.google.dev/gemini-api/docs/pricing (Dec 2026).
PRICES: dict[str, tuple[float, float]] = {
    "gemini-4-carbon": (4.00, 20.00),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
}
DEFAULT_PRICE = (1.50, 7.50)


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    pin, pout = PRICES.get(model, DEFAULT_PRICE)
    return round(tokens_in / 1e6 * pin + tokens_out / 1e6 * pout, 6)


@dataclass
class _Breaker:
    failures: int = 0
    opened_at: float = 0.0
    threshold: int = 5
    cooldown_s: float = 30.0

    def allow(self) -> bool:
        if self.failures < self.threshold:
            return True
        if time.monotonic() - self.opened_at > self.cooldown_s:
            self.failures = self.threshold - 1  # half-open: one trial request
            return True
        return False

    def success(self) -> None:
        self.failures = 0

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = time.monotonic()


class LLMRouter:
    def __init__(self, provider: LLMProvider):
        self.provider = provider
        self._breaker = _Breaker()
        self._lock = threading.Lock()

    def model_for(self, tier: Tier) -> str:
        s = get_settings()
        return {"cheap": s.llm_model_cheap, "agent": s.llm_model_agent, "strong": s.llm_model_strong}[tier]

    def generate(self, *, tier: Tier = "agent", system: str, turns: list[Turn],
                 tools: list[ToolSpec] | None = None, response_schema: dict[str, Any] | None = None,
                 temperature: float = 0.2, max_output_tokens: int = 4096) -> LLMResponse:
        s = get_settings()
        model = self.model_for(tier)
        with self._lock:
            if not self._breaker.allow():
                raise LLMError("LLM circuit breaker is open after repeated failures; try again shortly")
        last_exc: Exception | None = None
        for attempt in range(s.llm_max_retries):
            try:
                resp = self.provider.generate(
                    model=model, system=system, turns=turns, tools=tools,
                    response_schema=response_schema, temperature=temperature,
                    max_output_tokens=max_output_tokens,
                )
                with self._lock:
                    self._breaker.success()
                return resp
            except Exception as exc:  # network, 429, 5xx...
                last_exc = exc
                with self._lock:
                    self._breaker.failure()
                if attempt < s.llm_max_retries - 1:
                    time.sleep(min(8.0, (2 ** attempt) + random.random()))
        raise LLMError(f"LLM call failed after {s.llm_max_retries} attempts: {last_exc}") from last_exc

    def generate_json(self, *, tier: Tier = "cheap", system: str, prompt: str,
                      schema: dict[str, Any]) -> tuple[dict[str, Any], LLMResponse]:
        """Structured output with one repair attempt if the JSON is invalid."""
        turns = [Turn(role="user", text=prompt)]
        resp = self.generate(tier=tier, system=system, turns=turns, response_schema=schema, temperature=0)
        try:
            return json.loads(resp.text), resp
        except json.JSONDecodeError:
            turns += [Turn(role="model", text=resp.text),
                      Turn(role="user", text="That was not valid JSON for the schema. Return only valid JSON.")]
            resp2 = self.generate(tier=tier, system=system, turns=turns, response_schema=schema, temperature=0)
            try:
                return json.loads(resp2.text), resp2
            except json.JSONDecodeError as exc:
                raise LLMError("Model returned invalid JSON twice") from exc


_router: LLMRouter | None = None
# Per-thread override: scripted demo replays run in a background thread with their own
# FakeProvider and must not hijack the process-wide router that live runs use.
_local = threading.local()


@contextmanager
def use_router(router: LLMRouter) -> Iterator[LLMRouter]:
    """Route this thread's model calls through ``router`` for the duration of the block."""
    prev = getattr(_local, "router", None)
    _local.router = router
    try:
        yield router
    finally:
        _local.router = prev


def get_router() -> LLMRouter:
    global _router
    override = getattr(_local, "router", None)
    if override is not None:
        return override
    if _router is None:
        s = get_settings()
        if s.llm_provider == "fake":
            from .fake import FakeProvider

            _router = LLMRouter(FakeProvider())
        else:
            from .gemini import GeminiProvider

            _router = LLMRouter(GeminiProvider(s.gemini_api_key, s.llm_timeout_s))
    return _router


def set_router(router: LLMRouter | None) -> None:
    """Tests inject a router with a FakeProvider."""
    global _router
    _router = router
