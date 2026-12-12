"""Policy engine: decides allow / needs_approval / deny for every proposed tool call.

Deterministic code, no LLM involved. Rules come from ``policy.yaml`` and are
hot-reloaded when the file's mtime changes.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from ..config import get_settings

Verdict = Literal["allow", "needs_approval", "deny"]


@dataclass
class PolicyDecision:
    verdict: Verdict
    reason: str = ""
    approver_role: str = ""


@dataclass
class RunCounters:
    """Per-run usage the engine needs for budget rules."""

    steps: int = 0
    calls_per_tool: dict[str, int] = field(default_factory=dict)
    questions_this_turn: int = 0


class PolicyEngine:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or get_settings().policy_file)
        self._mtime = 0.0
        self._data: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._load()

    # ------------------------------------------------------------------ loading
    def _load(self) -> None:
        with self._lock:
            mtime = self.path.stat().st_mtime
            if mtime != self._mtime:
                self._data = yaml.safe_load(self.path.read_text()) or {}
                self._mtime = mtime

    @property
    def data(self) -> dict[str, Any]:
        self._load()
        return self._data

    @property
    def budgets(self) -> dict[str, Any]:
        return self.data.get("budgets", {})

    def tool_rule(self, name: str) -> dict[str, Any]:
        return (self.data.get("tools") or {}).get(name, {}) or {}

    # ------------------------------------------------------------------ queries
    def tools_for_stage(self, stage: str) -> list[str]:
        stages = self.data.get("stages", {})
        names = list(stages.get("always", [])) + list(stages.get(stage, []))
        forbidden = set(self.data.get("forbidden_tools", []))
        seen: set[str] = set()
        out = []
        for n in names:
            if n not in seen and n not in forbidden:
                seen.add(n)
                out.append(n)
        return out

    def check(self, *, tool: str, stage: str, actor_role: str, counters: RunCounters,
              case_cost_usd: float = 0.0, approved: bool = False) -> PolicyDecision:
        d = self.data
        b = self.budgets
        if tool in set(d.get("forbidden_tools", [])):
            return PolicyDecision("deny", f"'{tool}' is forbidden by policy (no production changes).")
        if tool not in self.tools_for_stage(stage):
            return PolicyDecision(
                "deny",
                f"'{tool}' is not available in stage '{stage}'. Available: {', '.join(self.tools_for_stage(stage))}.",
            )
        if counters.steps >= int(b.get("max_steps_per_run", 24)):
            return PolicyDecision("deny", "Step budget for this run is exhausted; escalate or ask the user.")
        if counters.calls_per_tool.get(tool, 0) >= int(b.get("max_calls_per_tool_per_run", 6)):
            return PolicyDecision("deny", f"'{tool}' has been called too many times this run; change approach.")
        if tool == "ask_user" and counters.questions_this_turn >= 1:
            return PolicyDecision("deny", "Only one ask_user call per turn; combine questions (max 2) into one call.")
        if case_cost_usd >= float(b.get("max_cost_usd_per_case", 1.5)) and tool not in ("escalate", "notify"):
            return PolicyDecision("deny", "Case cost budget reached; escalate to a human.")
        rule = self.tool_rule(tool)
        roles_any = rule.get("roles_any")
        if roles_any and actor_role not in roles_any:
            return PolicyDecision("deny", f"Acting user role '{actor_role}' may not use '{tool}'.")
        if rule.get("approval") == "required" and not approved:
            return PolicyDecision("needs_approval", f"'{tool}' requires approval by {rule.get('approver_role', 'admin')}.",
                                  approver_role=rule.get("approver_role", "admin"))
        return PolicyDecision("allow")


_engine: PolicyEngine | None = None


def get_policy() -> PolicyEngine:
    global _engine
    if _engine is None:
        _engine = PolicyEngine()
    return _engine
