"""Tool registry and gateway.

A tool is a plain Python function with a Pydantic argument model. The registry
turns the model into a JSON Schema function declaration for the LLM, validates the
model's arguments, and wraps every execution with timing, error capture and fault
injection. The *policy engine* decides whether a call may run; this module only
runs calls that were allowed.
"""
from __future__ import annotations

import json
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from ...llm.base import ToolSpec
from ...models import Case, User


@dataclass
class ToolContext:
    db: Session
    case: Case
    actor: User  # whose permissions the agent is acting with (requester of the case)
    run_id: int | None = None
    scratch: dict[str, Any] = field(default_factory=dict)  # per-run working memory
    # Live events queued by tools; the orchestrator publishes them after the step commits
    pending_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    end_turn: str = ""  # set by a tool (ask_user, escalate) to stop the run after this step

    def emit(self, event: str, data: dict[str, Any]) -> None:
        self.pending_events.append((event, data))


@dataclass
class ToolOutcome:
    ok: bool
    data: dict[str, Any]
    error: str = ""
    latency_ms: int = 0
    evidence_id: int | None = None

    def for_model(self) -> dict[str, Any]:
        """What the LLM sees: compact, never a stack trace."""
        if self.ok:
            out = dict(self.data)
            if self.evidence_id:
                out["evidence_id"] = self.evidence_id
            return out
        return {"error": self.error}


@dataclass
class ToolDef:
    name: str
    description: str
    group: str
    args_model: type[BaseModel]
    fn: Callable[[ToolContext, Any], dict[str, Any]]
    records_evidence: bool = False  # investigation tools store their output as evidence

    def spec(self) -> ToolSpec:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        # Gemini accepts standard JSON Schema via parameters_json_schema; inline $defs for safety.
        return ToolSpec(name=self.name, description=self.description,
                        parameters=_portable(_inline_refs(schema)))


_REGISTRY: dict[str, ToolDef] = {}


def tool(name: str, description: str, group: str, args: type[BaseModel], *, records_evidence: bool = False):
    def deco(fn: Callable[[ToolContext, Any], dict[str, Any]]):
        if name in _REGISTRY:
            raise ValueError(f"Duplicate tool name: {name}")
        _REGISTRY[name] = ToolDef(name, description.strip(), group, args, fn, records_evidence)
        return fn

    return deco


def get_tool(name: str) -> ToolDef | None:
    return _REGISTRY.get(name)


def all_tools() -> dict[str, ToolDef]:
    return dict(_REGISTRY)


def specs_for(names: list[str]) -> list[ToolSpec]:
    return [_REGISTRY[n].spec() for n in names if n in _REGISTRY]


class FaultInjected(RuntimeError):
    pass


class ToolError(Exception):
    """A tool refusing a call for a reason the model should read and act on (not a bug)."""


def execute(ctx: ToolContext, name: str, raw_args: dict[str, Any],
            fault_check: Callable[[str], dict[str, Any] | None] | None = None) -> ToolOutcome:
    t = _REGISTRY.get(name)
    if not t:
        return ToolOutcome(False, {}, f"Unknown tool '{name}'")
    try:
        args = t.args_model.model_validate(raw_args or {})
    except ValidationError as exc:
        return ToolOutcome(False, {}, f"Invalid arguments for {name}: {exc.errors(include_url=False)}")
    start = time.perf_counter()
    try:
        if fault_check:
            fault = fault_check(name)
            if fault:
                if fault.get("delay_s"):
                    time.sleep(float(fault["delay_s"]))
                if fault.get("error"):
                    raise FaultInjected(fault["error"])
        data = t.fn(ctx, args) or {}
        evidence_id = _store_evidence(ctx, t, args, data) if t.records_evidence else None
        return ToolOutcome(True, data, latency_ms=int((time.perf_counter() - start) * 1000),
                           evidence_id=evidence_id)
    except ToolError as exc:
        return ToolOutcome(False, {}, str(exc), latency_ms=int((time.perf_counter() - start) * 1000))
    except FaultInjected as exc:
        return ToolOutcome(False, {}, f"Tool failure (injected): {exc}",
                           latency_ms=int((time.perf_counter() - start) * 1000))
    except Exception as exc:  # tool bugs must never crash the agent loop
        traceback.print_exc()
        return ToolOutcome(False, {}, f"{type(exc).__name__}: {exc}",
                           latency_ms=int((time.perf_counter() - start) * 1000))


EVIDENCE_OUTPUT_CHARS = 12000


def _store_evidence(ctx: ToolContext, t: ToolDef, args: BaseModel, data: dict[str, Any]) -> int:
    """Investigation tools keep what they saw: input, raw output and a one-line summary."""
    from ...models import Evidence  # local import keeps the registry free of model imports at load

    summary = str(data.get("summary", ""))[:500]
    raw = json.dumps({k: v for k, v in data.items() if k != "summary"}, default=str, ensure_ascii=False, indent=1)
    if len(raw) > EVIDENCE_OUTPUT_CHARS:
        raw = raw[:EVIDENCE_OUTPUT_CHARS] + "\n... (truncated)"
    row = Evidence(case_id=ctx.case.id, tool=t.name, input=args.model_dump(mode="json"), output=raw,
                   summary=summary)
    ctx.db.add(row)
    ctx.db.flush()
    ctx.emit("evidence", {"id": row.id, "tool": t.name, "summary": summary})
    return row.id


# JSON Schema keywords every function-calling provider accepts. Others (pattern, minLength...)
# are dropped from what the model sees; Pydantic still enforces them when the call is validated.
_PORTABLE_KEYS = {"type", "description", "properties", "required", "items", "enum", "minimum", "maximum",
                  "minItems", "maxItems", "anyOf", "format", "nullable"}


def _portable(node: Any, in_properties: bool = False) -> Any:
    if isinstance(node, dict):
        if in_properties:  # keys are property names, not keywords
            return {k: _portable(v) for k, v in node.items()}
        out = {k: _portable(v, in_properties=(k == "properties")) for k, v in node.items() if k in _PORTABLE_KEYS}
        if "enum" in out:
            out["enum"] = [e for e in out["enum"] if e != ""] or out["enum"]
        return out
    if isinstance(node, list):
        return [_portable(x) for x in node]
    return node


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    defs = schema.pop("$defs", {})

    def walk(node: Any, in_properties: bool = False) -> Any:
        if isinstance(node, dict):
            if in_properties:  # keys are property names (a field may be called "title"), not keywords
                return {k: walk(v) for k, v in node.items()}
            if "$ref" in node and node["$ref"].startswith("#/$defs/"):
                target = defs.get(node["$ref"].split("/")[-1], {})
                merged = {**walk(target), **{k: v for k, v in node.items() if k != "$ref"}}
                merged.pop("title", None)
                return merged
            return {k: walk(v, in_properties=(k == "properties")) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(schema)
