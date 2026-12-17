"""Router behaviour on provider errors: quota fallback, per-minute waits, no retry on bad requests."""
from __future__ import annotations

from typing import Any

import pytest

from app.llm import router as R
from app.llm.base import LLMError, LLMResponse, Turn, Usage


class APIError(Exception):
    """Shaped like google-genai's APIError (code + details) without importing the SDK."""

    def __init__(self, code: int, quota_ids: list[str] | None = None, retry: str | None = None,
                 status: str | None = None):
        super().__init__(f"{code} error")
        self.code = code
        self.status = status
        details: list[dict[str, Any]] = []
        if quota_ids:
            details.append({"@type": "QuotaFailure", "violations": [{"quotaId": q} for q in quota_ids]})
        if retry:
            details.append({"@type": "RetryInfo", "retryDelay": retry})
        self.details = {"error": {"code": code, "details": details}}


class Provider:
    def __init__(self, behaviour):
        self.behaviour = behaviour  # model -> list of exceptions to raise before succeeding
        self.calls: list[str] = []

    def generate(self, *, model: str, **_: Any) -> LLMResponse:
        self.calls.append(model)
        queue = self.behaviour.get(model, [])
        if queue:
            exc = queue.pop(0)
            if exc is not None:
                raise exc
        return LLMResponse(text="ok", tool_calls=[], usage=Usage(1, 1), model=model, latency_ms=1)


@pytest.fixture(autouse=True)
def chains(monkeypatch):
    s = R.get_settings()
    for k, v in {"llm_model_strong": "strong-1", "llm_model_agent": "agent-1", "llm_model_cheap": "cheap-1",
                 "llm_fallback_strong": "strong-2", "llm_fallback_agent": "agent-2, agent-3",
                 "llm_fallback_cheap": "", "llm_fallback_enabled": True}.items():
        monkeypatch.setattr(s, k, v)
    return s


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(R.time, "sleep", lambda s: slept.append(s))
    return slept


def call(router: R.LLMRouter, tier: R.Tier = "strong") -> LLMResponse:
    return router.generate(tier=tier, system="s", turns=[Turn(role="user", text="hi")])


def test_classify_error():
    assert R.classify_error(APIError(429, ["GenerateRequestsPerDayPerProjectPerModel-FreeTier"], "47000s"))[0] \
        == "quota_exhausted"
    assert R.classify_error(APIError(429, ["GenerateRequestsPerMinutePerProjectPerModel-FreeTier"], "20s")) \
        == ("rate_limited", 20.0)
    assert R.classify_error(APIError(400))[0] == "fatal"
    assert R.classify_error(APIError(404))[0] == "unavailable"
    assert R.classify_error(APIError(400, status="FAILED_PRECONDITION"))[0] == "blocked"
    assert R.classify_error(APIError(403))[0] == "blocked"
    assert R.classify_error(APIError(401))[0] == "blocked"
    assert R.classify_error(APIError(503))[0] == "transient"
    assert R.classify_error(TimeoutError())[0] == "transient"


def test_chain_order_and_dedup(chains, monkeypatch):
    router = R.LLMRouter(Provider({}))
    assert router.chain_for("strong") == ["strong-1", "strong-2", "agent-1", "agent-2", "agent-3", "cheap-1"]
    assert router.chain_for("agent") == ["agent-1", "agent-2", "agent-3", "cheap-1"]
    assert router.chain_for("cheap") == ["cheap-1"]
    monkeypatch.setattr(chains, "llm_fallback_agent", "cheap-1,agent-1")
    assert router.chain_for("agent") == ["agent-1", "cheap-1"]
    monkeypatch.setattr(chains, "llm_fallback_enabled", False)
    assert router.chain_for("strong") == ["strong-1"]


def test_daily_quota_falls_back_along_the_chain_and_remembers():
    daily = APIError(429, ["GenerateRequestsPerDayPerProjectPerModel-FreeTier"], "3600s")
    p = Provider({"agent-1": [daily], "agent-2": [daily]})
    router = R.LLMRouter(p)
    assert call(router, "agent").model == "agent-3"
    assert call(router, "agent").model == "agent-3"  # exhausted models are skipped, not retried
    assert p.calls == ["agent-1", "agent-2", "agent-3", "agent-3"]
    assert set(router.available()) == {"agent-1", "agent-2"}


def test_unknown_model_falls_back():
    p = Provider({"strong-1": [APIError(404)]})
    assert call(R.LLMRouter(p)).model == "strong-2"


def test_per_minute_limit_waits_then_succeeds(no_sleep):
    rate = APIError(429, ["GenerateRequestsPerMinutePerProjectPerModel-FreeTier"], "12s")
    p = Provider({"agent-1": [rate, rate]})
    assert call(R.LLMRouter(p), "agent").model == "agent-1"
    assert len(no_sleep) == 2 and all(12 <= x < 14 for x in no_sleep)


def test_bad_request_is_not_retried_or_fallen_back():
    p = Provider({"agent-1": [APIError(400)] * 3})
    with pytest.raises(LLMError):
        call(R.LLMRouter(p), "agent")
    assert p.calls == ["agent-1"]


def test_whole_chain_exhausted_raises():
    daily = APIError(429, ["GenerateRequestsPerDayPerProjectPerModel-FreeTier"], "3600s")
    p = Provider({m: [daily] for m in ("agent-1", "agent-2", "agent-3", "cheap-1")})
    with pytest.raises(LLMError, match="No model with quota left"):
        call(R.LLMRouter(p), "agent")


def test_region_block_skips_the_whole_provider_and_falls_back(chains, monkeypatch):
    """Gemini answers 400 FAILED_PRECONDITION ("User location is not supported") from unsupported cloud regions:
    every Gemini model will refuse, so skip them all and go straight to the other provider."""
    monkeypatch.setattr(chains, "llm_fallback_agent", "agent-2, nim:vendor/model")
    blocked = APIError(400, status="FAILED_PRECONDITION")
    gemini = Provider({"agent-1": [blocked]})
    nim = Provider({})
    router = R.LLMRouter(gemini, {"nim": nim})
    assert call(router, "agent").model == "nim:vendor/model"
    assert gemini.calls == ["agent-1"]  # agent-2 and cheap-1 are not tried: same provider
    assert call(router, "agent").model == "nim:vendor/model"
    assert gemini.calls == ["agent-1"] and nim.calls == ["vendor/model", "vendor/model"]
    assert {"agent-1", "agent-2", "cheap-1"} <= set(router.available())


def test_region_block_with_no_other_provider_raises():
    p = Provider({"agent-1": [APIError(400, status="FAILED_PRECONDITION")]})
    with pytest.raises(LLMError, match="No model with quota left"):
        call(R.LLMRouter(p), "agent")
    assert p.calls == ["agent-1"]
