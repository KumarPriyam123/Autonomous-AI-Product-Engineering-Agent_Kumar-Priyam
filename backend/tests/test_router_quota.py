"""Router behaviour on provider errors: quota fallback, per-minute waits, no retry on bad requests."""
from __future__ import annotations

from typing import Any

import pytest

from app.llm import router as R
from app.llm.base import LLMError, LLMResponse, Turn, Usage


class APIError(Exception):
    """Shaped like google-genai's APIError (code + details) without importing the SDK."""

    def __init__(self, code: int, quota_ids: list[str] | None = None, retry: str | None = None):
        super().__init__(f"{code} error")
        self.code = code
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
    assert R.classify_error(APIError(503))[0] == "transient"
    assert R.classify_error(TimeoutError())[0] == "transient"


def test_daily_quota_falls_back_to_next_tier_and_remembers():
    s = R.get_settings()
    daily = APIError(429, ["GenerateRequestsPerDayPerProjectPerModel-FreeTier"], "3600s")
    p = Provider({s.llm_model_strong: [daily]})
    router = R.LLMRouter(p)
    assert call(router).model == s.llm_model_agent
    assert call(router).model == s.llm_model_agent  # the exhausted model is skipped, not retried
    assert p.calls == [s.llm_model_strong, s.llm_model_agent, s.llm_model_agent]


def test_per_minute_limit_waits_then_succeeds(no_sleep):
    s = R.get_settings()
    rate = APIError(429, ["GenerateRequestsPerMinutePerProjectPerModel-FreeTier"], "12s")
    p = Provider({s.llm_model_agent: [rate, rate]})
    assert call(R.LLMRouter(p), "agent").model == s.llm_model_agent
    assert len(no_sleep) == 2 and all(12 <= x < 14 for x in no_sleep)


def test_bad_request_is_not_retried():
    s = R.get_settings()
    p = Provider({s.llm_model_agent: [APIError(400)] * 3})
    with pytest.raises(LLMError):
        call(R.LLMRouter(p), "agent")
    assert p.calls == [s.llm_model_agent]


def test_all_tiers_exhausted_raises():
    s = R.get_settings()
    daily = APIError(429, ["GenerateRequestsPerDayPerProjectPerModel-FreeTier"], "3600s")
    p = Provider({m: [daily] for m in (s.llm_model_strong, s.llm_model_agent, s.llm_model_cheap)})
    with pytest.raises(LLMError, match="Quota used up"):
        call(R.LLMRouter(p))
