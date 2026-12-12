"""NVIDIA NIM / OpenAI-compatible provider: message mapping, tool calls, errors, and routing as a fallback."""
from __future__ import annotations

import json

import httpx
import pytest

from app.llm import router as R
from app.llm.base import LLMResponse, ToolCall, ToolResult, ToolSpec, Turn, Usage
from app.llm.openai_compat import OpenAICompatProvider, ProviderHTTPError, to_messages

TOOL = ToolSpec("record_fact", "Record a fact", {"type": "object", "properties": {"key": {"type": "string"}},
                                                 "required": ["key"]})


def provider(handler) -> tuple[OpenAICompatProvider, list[dict]]:
    seen: list[dict] = []

    def h(req: httpx.Request) -> httpx.Response:
        seen.append({"url": str(req.url), "auth": req.headers.get("authorization"), "body": json.loads(req.content)})
        return handler(req)

    client = httpx.Client(transport=httpx.MockTransport(h))
    return OpenAICompatProvider("k-test", "https://nim.example/v1", client=client), seen


def ok(message: dict, finish: str = "stop") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": finish}],
                                     "usage": {"prompt_tokens": 11, "completion_tokens": 3}})


def test_messages_pair_tool_calls_with_results_even_without_ids():
    turns = [Turn(role="user", text="hi"),
             Turn(role="model", text="", tool_calls=[ToolCall("a", {"x": 1}), ToolCall("b", {})]),
             Turn(role="tool", tool_results=[ToolResult("a", {"ok": True}), ToolResult("b", {"ok": False})]),
             Turn(role="model", text="done")]
    m = to_messages("sys", turns)
    assert [x["role"] for x in m] == ["system", "user", "assistant", "tool", "tool", "assistant"]
    ids = [c["id"] for c in m[2]["tool_calls"]]
    assert len(set(ids)) == 2 and [m[3]["tool_call_id"], m[4]["tool_call_id"]] == ids
    assert json.loads(m[2]["tool_calls"][0]["function"]["arguments"]) == {"x": 1}


def test_generate_parses_tool_calls_and_usage():
    p, seen = provider(lambda r: ok({"content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "record_fact", "arguments": '{"key": "k"}'}}]},
        "tool_calls"))
    r = p.generate(model="moonshotai/kimi-k3.1-pro", system="s", turns=[Turn(role="user", text="hi")], tools=[TOOL],
                   max_output_tokens=100)
    assert [(c.name, c.args, c.id) for c in r.tool_calls] == [("record_fact", {"key": "k"}, "c1")]
    assert (r.usage.tokens_in, r.usage.tokens_out) == (11, 3)
    body = seen[0]["body"]
    assert seen[0]["url"] == "https://nim.example/v1/chat/completions" and seen[0]["auth"] == "Bearer k-test"
    assert body["model"] == "moonshotai/kimi-k3.1-pro" and body["max_tokens"] == 100
    assert body["tools"][0]["function"]["name"] == "record_fact"


def test_length_stop_is_reported_as_max_tokens_and_json_mode():
    p, seen = provider(lambda r: ok({"content": '```json\n{"a": 1}\n```'}, "length"))
    r = p.generate(model="m", system="s", turns=[Turn(role="user", text="hi")], response_schema={"type": "object"})
    assert r.finish_reason == "MAX_TOKENS" and json.loads(r.text) == {"a": 1}
    assert seen[0]["body"]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("status,kind", [(429, "rate_limited"), (404, "unavailable"), (400, "fatal"),
                                         (503, "transient")])
def test_errors_classify_like_gemini(status, kind):
    p, _ = provider(lambda r: httpx.Response(status, text="nope"))
    with pytest.raises(ProviderHTTPError) as e:
        p.generate(model="m", system="s", turns=[Turn(role="user", text="hi")])
    assert R.classify_error(e.value)[0] == kind


class Stub:
    def __init__(self, fail: set[str] | None = None):
        self.fail, self.calls = fail or set(), []

    def generate(self, *, model, **_):
        self.calls.append(model)
        if model in self.fail:
            raise ProviderHTTPError(404, "gone")
        return LLMResponse(text="ok", tool_calls=[], usage=Usage(1, 1), model=model, latency_ms=1)


@pytest.fixture
def chains(monkeypatch):
    s = R.get_settings()
    for k, v in {"llm_model_agent": "agent-1", "llm_model_cheap": "cheap-1", "llm_fallback_enabled": True,
                 "llm_fallback_agent": "nim:vendor/big,nim:vendor/small", "llm_fallback_cheap": ""}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)


def test_nim_entries_are_dropped_without_a_key(chains):
    assert R.LLMRouter(Stub()).chain_for("agent") == ["agent-1", "cheap-1"]


def test_falls_back_to_nim_with_prefixed_name_and_zero_cost(chains):
    gemini, nim = Stub(fail={"agent-1"}), Stub()
    r = R.LLMRouter(gemini, {"nim": nim})
    assert r.chain_for("agent") == ["agent-1", "nim:vendor/big", "nim:vendor/small", "cheap-1"]
    resp = r.generate(tier="agent", system="s", turns=[Turn(role="user", text="hi")])
    assert resp.model == "nim:vendor/big" and nim.calls == ["vendor/big"]
    assert R.cost_usd(resp.model, 10_000, 10_000) == 0.0


def test_breakers_are_per_provider(chains):
    gemini, nim = Stub(fail={"agent-1"}), Stub()
    r = R.LLMRouter(gemini, {"nim": nim})
    for _ in range(3):  # trip the default provider's breaker; NIM must keep serving
        r._exhausted_until.clear()
        assert r.generate(tier="agent", system="s", turns=[Turn(role="user", text="hi")]).model == "nim:vendor/big"


def test_overloaded_model_falls_through_to_the_next_one(chains):
    """NIM's shared endpoints answer 503 "Overloaded" for minutes at a time (seen live on Kimi K3.1 Pro): after its
    retries the router must try the next model rather than fail the run."""
    class Overloaded(Stub):
        def generate(self, *, model, **kw):
            if model == "vendor/big":
                self.calls.append(model)
                raise ProviderHTTPError(503, '{"type":"Overloaded"}')
            return super().generate(model=model, **kw)

    gemini, nim = Stub(fail={"agent-1"}), Overloaded()
    r = R.LLMRouter(gemini, {"nim": nim})
    resp = r.generate(tier="agent", system="s", turns=[Turn(role="user", text="hi")])
    assert resp.model == "nim:vendor/small"
    assert nim.calls.count("vendor/big") == R.get_settings().llm_max_retries
    assert "nim:vendor/big" in r.available()  # rested briefly, not for hours
    assert r.available()["nim:vendor/big"] <= R.FAILING_SKIP_S
