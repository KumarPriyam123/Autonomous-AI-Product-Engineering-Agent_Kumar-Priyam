import pytest

from app.llm.base import LLMError
from app.llm.fake import FakeProvider
from app.llm.router import LLMRouter, cost_usd


def test_cost_table():
    assert cost_usd("gemini-4-hydrogen", 1_000_000, 0) == 1.5
    assert cost_usd("gemini-3.5-flash-lite", 0, 1_000_000) == 2.5


def test_generate_json_repairs_once():
    fake = FakeProvider([{"text": "not json"}, {"text": '{"label": "bug"}'}])
    data, _ = LLMRouter(fake).generate_json(system="s", prompt="p", schema={"type": "object"})
    assert data == {"label": "bug"}


def test_generate_json_fails_safely_after_repair():
    fake = FakeProvider([{"text": "nope"}, {"text": "still nope"}])
    with pytest.raises(LLMError):
        LLMRouter(fake).generate_json(system="s", prompt="p", schema={"type": "object"})


def test_retries_then_raises(monkeypatch):
    class Boom:
        name = "boom"

        def generate(self, **kw):
            raise RuntimeError("503")

    monkeypatch.setattr("time.sleep", lambda *_: None)
    with pytest.raises(LLMError):
        LLMRouter(Boom()).generate(system="s", turns=[])
