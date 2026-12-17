"""Model routing, cost accounting, retries and a circuit breaker.

Tiers keep cost down: cheap work (summaries, fact extraction, duplicate checks) goes
to the cheap model, the agent loop to the default model, and only hard reasoning
(root cause after a failed fix, eval judging) to the strong model.
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from ..config import get_settings
from .base import LLMError, LLMProvider, LLMResponse, ToolSpec, Turn

log = logging.getLogger("credresolve.llm")

Tier = Literal["cheap", "agent", "strong"]

# USD per 1M tokens (paid tier, standard). Source: ai.google.dev/gemini-api/docs/pricing (Dec 2026).
PRICES: dict[str, tuple[float, float]] = {
    "gemini-4-carbon": (4.00, 20.00),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
}
DEFAULT_PRICE = (1.50, 7.50)
FREE_PREFIXES = ("nim:",)  # NVIDIA's hosted trial endpoints don't bill per token


MAX_RATE_WAITS = 6
FAILING_SKIP_S = 120.0
BLOCKED_SKIP_S = 6 * 3600.0  # provider refuses this deployment outright (region, bad or revoked key)  # how long a model that keeps failing (not out of quota) is skipped
MAX_RATE_WAIT_S = 65.0


class _QuotaExhausted(Exception):
    """The model can't serve calls for a while (quota gone, or the model doesn't exist for this key)."""

    def __init__(self, retry_s: float | None, msg: str, kind: str = "Quota used up", provider_wide: bool = False):
        super().__init__(msg)
        self.retry_s = retry_s
        self.kind = kind
        self.provider_wide = provider_wide  # every model of this provider is affected, not just this one


def _short(exc: Exception | None) -> str:
    return str(exc)[:300] if exc else ""


def _error_status(exc: Exception) -> str:
    """The provider's status word (``FAILED_PRECONDITION``, ``PERMISSION_DENIED``...), when it gives one."""
    status = getattr(exc, "status", None)
    if isinstance(status, str) and status:
        return status.upper()
    details = getattr(exc, "details", None)
    err = details.get("error", {}) if isinstance(details, dict) else {}
    status = err.get("status") if isinstance(err, dict) else None
    return status.upper() if isinstance(status, str) else ""


def classify_error(exc: Exception) -> tuple[str, float | None]:
    """Sort a provider error into ``quota_exhausted`` (daily/no quota: fall back), ``unavailable`` (404: fall back),
    ``blocked`` (the provider refuses this deployment: region not supported, bad or revoked key; skip every model of
    that provider and fall back), ``rate_limited`` (per-minute: wait and retry), ``fatal`` (other 4xx: don't retry)
    or ``transient`` (5xx, network: retry with backoff).
    Reads google-genai's ``APIError`` by duck typing so other providers and fakes still work."""
    code = getattr(exc, "code", None)
    if not isinstance(code, int):
        return "transient", None
    if code in (401, 403) or (code == 400 and _error_status(exc) in ("FAILED_PRECONDITION", "PERMISSION_DENIED")):
        # e.g. Gemini's "User location is not supported for the API use." from an unsupported cloud region
        return "blocked", BLOCKED_SKIP_S
    if code == 429:
        retry_s: float | None = None
        quota_ids: list[str] = []
        details = getattr(exc, "details", None)
        err = details.get("error", {}) if isinstance(details, dict) else {}
        for d in err.get("details", []) or []:
            if not isinstance(d, dict):
                continue
            delay = d.get("retryDelay")
            if isinstance(delay, str) and delay.endswith("s"):
                try:
                    retry_s = float(delay[:-1])
                except ValueError:
                    pass
            quota_ids += [v.get("quotaId", "") for v in d.get("violations", []) or [] if isinstance(v, dict)]
        daily = any("PerDay" in q for q in quota_ids)
        if daily or (retry_s is not None and retry_s > MAX_RATE_WAIT_S):
            return "quota_exhausted", retry_s
        return "rate_limited", retry_s
    if code in (408, 409):
        return "transient", None
    if code == 404:  # model retired, renamed or not offered to this key: skip it for a while
        return "unavailable", 6 * 3600.0
    if 400 <= code < 500:
        return "fatal", None
    return "transient", None


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    if model.startswith(FREE_PREFIXES):
        return 0.0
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
    def __init__(self, provider: LLMProvider, extra: dict[str, LLMProvider] | None = None):
        """``provider`` serves plain model names; ``extra`` serves prefixed ones (``nim:moonshotai/kimi-k3.1-pro``)."""
        self.provider = provider
        self.extra = dict(extra or {})
        self._breakers: dict[str, _Breaker] = {}  # one per provider: a Gemini outage must not block the NIM fallback
        self._lock = threading.Lock()
        self._exhausted_until: dict[str, float] = {}  # model -> monotonic time its quota should be back

    def model_for(self, tier: Tier) -> str:
        s = get_settings()
        return {"cheap": s.llm_model_cheap, "agent": s.llm_model_agent, "strong": s.llm_model_strong}[tier]

    def generate(self, *, tier: Tier = "agent", system: str, turns: list[Turn],
                 tools: list[ToolSpec] | None = None, response_schema: dict[str, Any] | None = None,
                 temperature: float = 0.2, max_output_tokens: int = 4096) -> LLMResponse:
        """Call the tier's model. When that model's quota is used up (free tier daily limit, or a model the key
        has no quota for), fall back to the next cheaper tier instead of failing the whole run."""
        chain = self.chain_for(tier)
        last: LLMError | None = None
        for model in chain:
            if self._exhausted_until.get(model, 0) > time.monotonic():
                continue
            try:
                return self._generate_on(model, system=system, turns=turns, tools=tools,
                                         response_schema=response_schema, temperature=temperature,
                                         max_output_tokens=max_output_tokens)
            except _QuotaExhausted as exc:
                until = time.monotonic() + min(exc.retry_s or 3600.0, 6 * 3600.0)
                route = self._provider(model)
                same = [m for m in chain if exc.provider_wide and route and self._same_provider(m, route[0])]
                with self._lock:
                    for m in same or [model]:
                        self._exhausted_until[m] = until
                log.warning("LLM model %s skipped (%s); trying the next in the %s chain", model, exc.kind, tier)
                last = LLMError(f"{exc.kind} for {model}: {exc}")
        raise LLMError(f"No model with quota left for tier {tier} (tried {', '.join(chain)})"
                       + (f"; last: {last}" if last else ""))

    def chain_for(self, tier: Tier) -> list[str]:
        """Models to try for a tier, in order: the tier's model, its fallbacks, then cheaper tiers' chains."""
        s = get_settings()
        if not s.llm_fallback_enabled:
            return [self.model_for(tier)]
        extra = {"strong": s.llm_fallback_strong, "agent": s.llm_fallback_agent, "cheap": s.llm_fallback_cheap}
        order: list[Tier] = ["strong", "agent", "cheap"]
        out: list[str] = []
        for t in order[order.index(tier):]:
            for m in [self.model_for(t), *(x.strip() for x in extra[t].split(","))]:
                if m and m not in out and self._provider(m) is not None:
                    out.append(m)
        return out

    def _provider(self, model: str) -> tuple[str, LLMProvider, str] | None:
        """(provider key, provider, model name as the provider knows it), or None when that provider isn't set up."""
        prefix, sep, rest = model.partition(":")
        if sep and "/" not in prefix:  # "nim:vendor/model"
            p = self.extra.get(prefix)
            return (prefix, p, rest) if p is not None else None
        return ("default", self.provider, model)

    def _same_provider(self, model: str, key: str) -> bool:
        route = self._provider(model)
        return route is not None and route[0] == key

    def available(self) -> dict[str, float]:
        """Models currently skipped, with seconds until they are tried again (for the admin screen and logs)."""
        now = time.monotonic()
        return {m: round(t - now) for m, t in self._exhausted_until.items() if t > now}

    def _generate_on(self, model: str, **kw: Any) -> LLMResponse:
        s = get_settings()
        route = self._provider(model)
        if route is None:
            raise LLMError(f"No provider configured for {model}")
        key, provider, name = route
        with self._lock:
            breaker = self._breakers.setdefault(key, _Breaker())
            if not breaker.allow():
                raise _QuotaExhausted(60.0, f"circuit breaker open for provider {key}", "Provider failing")
        last_exc: Exception | None = None
        attempt = rate_waits = 0
        while attempt < s.llm_max_retries:
            try:
                resp = provider.generate(model=name, **kw)
                resp.model = model  # keep the routed name (with its provider prefix) for cost and the activity log
                with self._lock:
                    breaker.success()
                return resp
            except Exception as exc:  # network, 429, 5xx...
                last_exc = exc
                kind, retry_s = classify_error(exc)
                if kind in ("quota_exhausted", "unavailable"):
                    raise _QuotaExhausted(retry_s, _short(exc), "Quota used up" if kind == "quota_exhausted"
                                          else "Model unavailable") from exc
                if kind == "blocked":
                    raise _QuotaExhausted(retry_s, _short(exc), "Provider refused this deployment",
                                          provider_wide=True) from exc
                if kind == "rate_limited" and rate_waits < MAX_RATE_WAITS:
                    # per-minute limit: wait as long as the API asks, without burning a retry or the breaker
                    rate_waits += 1
                    time.sleep(min(MAX_RATE_WAIT_S, (retry_s or 10.0) + random.random()))
                    continue
                with self._lock:
                    breaker.failure()
                if kind == "fatal":  # bad request: retrying the same call cannot help
                    break
                attempt += 1
                if attempt < s.llm_max_retries:
                    time.sleep(min(8.0, (2 ** attempt) + random.random()))
        if attempt >= s.llm_max_retries:
            # still failing after every retry (overloaded, 5xx, timeouts): rest this model briefly and let the chain
            # try the next one instead of failing the whole run
            raise _QuotaExhausted(FAILING_SKIP_S, f"failed after {attempt} attempts: {_short(last_exc)}",
                                  "Model failing") from last_exc
        raise LLMError(f"LLM call failed after {max(1, attempt)} attempts: {_short(last_exc)}") from last_exc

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

            extra: dict[str, LLMProvider] = {}
            if s.nvidia_api_key:
                from .openai_compat import OpenAICompatProvider

                extra["nim"] = OpenAICompatProvider(s.nvidia_api_key, s.nvidia_base_url, s.nvidia_timeout_s)
            _router = LLMRouter(GeminiProvider(s.gemini_api_key, s.llm_timeout_s), extra)
    return _router


def set_router(router: LLMRouter | None) -> None:
    """Tests inject a router with a FakeProvider."""
    global _router
    _router = router
