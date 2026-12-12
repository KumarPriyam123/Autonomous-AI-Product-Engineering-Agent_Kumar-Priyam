"""Gemini provider using the official ``google-genai`` SDK.

Automatic function calling is disabled on purpose: the platform's own loop decides
whether each tool call is allowed (policy engine) before anything runs.
"""
from __future__ import annotations

import time
from typing import Any

from google import genai
from google.genai import types

from .base import LLMResponse, ToolCall, ToolSpec, Turn, Usage

FOREIGN_SIGNATURE = b"skip_thought_signature_validator"


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, timeout_s: float = 90.0):
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        self._client = genai.Client(
            api_key=api_key,
            # v1beta: preview models and "-latest" aliases (used in the fallback chains) are not served on v1
            http_options=types.HttpOptions(timeout=int(timeout_s * 1000), api_version="v1beta"),
        )

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _to_contents(turns: list[Turn]) -> list[types.Content]:
        contents: list[types.Content] = []
        for t in turns:
            if t.role == "model" and t.raw is not None:
                contents.append(t.raw)  # replay verbatim (keeps thought signatures)
                continue
            if t.role == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=t.text or " ")]))
            elif t.role == "model":
                parts: list[types.Part] = []
                if t.text:
                    parts.append(types.Part(text=t.text))
                for c in t.tool_calls:
                    # A call made by another model (fallback provider) has no Gemini thought signature; Gemini's
                    # documented placeholder lets it be replayed instead of rejecting the whole request.
                    parts.append(types.Part(function_call=types.FunctionCall(name=c.name, args=c.args, id=c.id or None),
                                            thought_signature=FOREIGN_SIGNATURE))
                contents.append(types.Content(role="model", parts=parts or [types.Part(text=" ")]))
            elif t.role == "tool":
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part(
                                function_response=types.FunctionResponse(
                                    name=r.name, response=r.content, id=r.id or None
                                )
                            )
                            for r in t.tool_results
                        ],
                    )
                )
        return contents

    @staticmethod
    def _to_tools(tools: list[ToolSpec]) -> list[types.Tool]:
        return [
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name=t.name, description=t.description, parameters_json_schema=t.parameters
                    )
                    for t in tools
                ]
            )
        ]

    # ------------------------------------------------------------------ API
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
    ) -> LLMResponse:
        cfg: dict[str, Any] = {
            "system_instruction": system,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        if tools:
            cfg["tools"] = self._to_tools(tools)
            cfg["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="AUTO")
            )
        if response_schema:
            cfg["response_mime_type"] = "application/json"
            cfg["response_json_schema"] = response_schema

        start = time.perf_counter()
        resp = self._client.models.generate_content(
            model=model, contents=self._to_contents(turns), config=types.GenerateContentConfig(**cfg)
        )
        latency = int((time.perf_counter() - start) * 1000)

        cand = resp.candidates[0] if resp.candidates else None
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        if cand and cand.content and cand.content.parts:
            for p in cand.content.parts:
                if p.function_call:
                    calls.append(
                        ToolCall(name=p.function_call.name, args=dict(p.function_call.args or {}),
                                 id=p.function_call.id or "")
                    )
                elif p.text and not p.thought:
                    text_parts.append(p.text)
        um = resp.usage_metadata
        usage = Usage(
            tokens_in=(um.prompt_token_count or 0) if um else 0,
            tokens_out=((um.candidates_token_count or 0) + (um.thoughts_token_count or 0)) if um else 0,
            cached_in=(um.cached_content_token_count or 0) if um else 0,
        )
        return LLMResponse(
            text="".join(text_parts).strip(),
            tool_calls=calls,
            usage=usage,
            model=model,
            latency_ms=latency,
            raw_turn=cand.content if cand else None,
            finish_reason=str(cand.finish_reason) if cand and cand.finish_reason else "",
        )
