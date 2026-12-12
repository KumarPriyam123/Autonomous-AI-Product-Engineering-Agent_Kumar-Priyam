"""Fault injection for the live evaluation.

Admins flip flags from the UI (or API) to break a tool, slow the sandbox, corrupt
LLM output or force test failures, and show how the agent recovers.

Known flags:
  tool_error:<tool_name>   -> that tool raises        params: {"error": "..."}
  tool_delay:<tool_name>   -> that tool sleeps        params: {"delay_s": 5}
  llm_malformed            -> next LLM reply is garbage (exercises repair/retry)
  force_test_failure       -> run_tests always fails  (Scenario 5 on demand)
  followup_error           -> follow-up delivery raises (exercises retry + backoff)
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FaultFlag

KNOWN_FLAGS: list[dict[str, str]] = [
    {"name": "tool_error:query_logs", "label": "Log search is down", "group": "tools"},
    {"name": "tool_error:query_db_readonly", "label": "Read replica unreachable", "group": "tools"},
    {"name": "tool_delay:call_api_readonly", "label": "Sandbox API slow (5 s)", "group": "tools"},
    {"name": "tool_error:open_pr", "label": "GitHub API failing", "group": "tools"},
    {"name": "llm_malformed", "label": "LLM returns malformed output", "group": "llm"},
    {"name": "force_test_failure", "label": "Force fix tests to fail", "group": "sandbox"},
    {"name": "followup_error", "label": "Follow-up delivery failing", "group": "ownership"},
]


def is_enabled(db: Session, name: str) -> bool:
    f = db.execute(select(FaultFlag).where(FaultFlag.name == name)).scalar_one_or_none()
    return bool(f and f.enabled)


def set_flag(db: Session, name: str, enabled: bool, params: dict[str, Any] | None = None) -> FaultFlag:
    f = db.execute(select(FaultFlag).where(FaultFlag.name == name)).scalar_one_or_none()
    if not f:
        f = FaultFlag(name=name, enabled=enabled, params=params or {})
        db.add(f)
    else:
        f.enabled = enabled
        if params is not None:
            f.params = params
    db.flush()
    return f


def tool_fault(db: Session, tool_name: str) -> dict[str, Any] | None:
    """Used by the tool gateway before executing a tool."""
    out: dict[str, Any] = {}
    for flag in db.execute(select(FaultFlag).where(FaultFlag.enabled.is_(True))).scalars():
        if flag.name == f"tool_error:{tool_name}":
            out["error"] = flag.params.get("error", f"{tool_name} is unavailable (injected fault)")
        if flag.name == f"tool_delay:{tool_name}":
            out["delay_s"] = flag.params.get("delay_s", 5)
    return out or None
