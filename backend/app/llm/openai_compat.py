"""OpenAI-compatible chat-completions provider (NVIDIA NIM at build.nvidia.com, and anything else that speaks the
same API).

Used as a fallback behind Gemini: the router reaches it through chain entries such as
``nim:moonshotai/kimi-k3.1-pro``. Like the Gemini provider it never runs tools itself; it only returns the calls the
model asked for, and the platform's policy engine decides.
"""
from __future__ import annotations

import json
import time
from typing import Any

import httpx

from .base import LLMResponse, ToolCall, ToolSpec, Turn, Usage


class ProviderHTTPError(RuntimeError):
    """An HTTP error with ``code`` and ``details``, shaped like google-genai's APIError so the router's
    ``classify_error`` treats both providers the same way."""

    def __init__(self, code: int, message: str, retry_after_s: float | None = None):
        super().__init__(f"{code} {message[:300]}")
        self.code = code
        details: list[dict[str, Any]] = []
        if retry_after_s is not None:
            details.append({"@type": "RetryInfo", "retryDelay": f"{retry_after_s:g}s"})
        self.details = {"error": {"code": code, "message": message[:500], "details": details}}


def _call_ids(turns: list[Turn]) -> list[list[str]]:
    """OpenAI needs an id on every tool call and the matching id on its result. Gemini ids can be empty, so make
    stable ones per model turn and reuse them, in order, for the tool turn that follows."""
    ids: list[list[str]] = []
    n = 0
    for t in turns:
        row: list[str] = []
        if t.role == "model":
            for c in t.tool_calls:
                n += 1
                row.append(c.id or f"call_{n}")
        ids.append(row)
    return ids


def to_messages(system: str, turns: list[Turn]) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = [{"role": "system", "content": system}]
    ids = _call_ids(turns)
    pending: list[str] = []
    for t, row in zip(turns, ids, strict=True):
        if t.role == "user":
            msgs.append({"role": "user", "content": t.text or " "})
        elif t.role == "model":
            m: dict[str, Any] = {"role": "assistant", "content": t.text or ""}
            if t.tool_calls:
                m["tool_calls"] = [{"id": cid, "type": "function",
                                    "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
                                   for c, cid in zip(t.tool_calls, row, strict=True)]
            pending = row
            msgs.append(m)
        elif t.role == "tool":
            for i, r in enumerate(t.tool_results):
                cid = r.id or (pending[i] if i < len(pending) else f"call_r{i}")
                msgs.append({"role": "tool", "tool_call_id": cid,
                             "content": json.dumps(r.content, ensure_ascii=False, default=str)})
            pending = []
    return msgs


class OpenAICompatProvider:
    name = "openai_compat"

    def __init__(self, api_key: str, base_url: str, timeout_s: float = 180.0, client: httpx.Client | None = None):
        if not api_key:
            raise ValueError("API key is not set")
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        self._client = client or httpx.Client(timeout=timeout_s)

    def generate(self, *, model: str, system: str, turns: list[Turn], tools: list[ToolSpec] | None = None,
                 response_schema: dict[str, Any] | None = None, temperature: float = 0.2,
                 max_output_tokens: int = 4096) -> LLMResponse:
        if response_schema:
            system = (system + "\n\nReply with only a JSON object that matches this JSON Schema, no prose:\n"
                      + json.dumps(response_schema))
        body: dict[str, Any] = {"model": model, "messages": to_messages(system, turns), "temperature": temperature,
                                "max_tokens": max_output_tokens, "stream": False}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                               "parameters": t.parameters}} for t in tools]
            body["tool_choice"] = "auto"
        if response_schema:
            body["response_format"] = {"type": "json_object"}

        start = time.perf_counter()
        try:
            r = self._client.post(self._url, headers=self._headers, json=body)
        except httpx.TimeoutException as exc:
            raise ProviderHTTPError(408, f"timeout: {exc}") from exc
        latency = int((time.perf_counter() - start) * 1000)
        if r.status_code >= 400:
            retry = r.headers.get("retry-after")
            raise ProviderHTTPError(r.status_code, r.text, float(retry) if retry and retry.isdigit() else None)

        data = r.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed": fn.get("arguments")}  # the registry's validation reports it to the model
            calls.append(ToolCall(name=fn.get("name", ""), args=args if isinstance(args, dict) else {}, id=c.get("id", "")))
        text = (msg.get("content") or "").strip()
        if response_schema and text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        u = data.get("usage") or {}
        finish = choice.get("finish_reason") or ""
        return LLMResponse(text=text, tool_calls=calls,
                           usage=Usage(tokens_in=u.get("prompt_tokens", 0), tokens_out=u.get("completion_tokens", 0)),
                           model=model, latency_ms=latency, raw_turn=None,
                           finish_reason="MAX_TOKENS" if finish == "length" else finish.upper())
