"""Dialer: decides whether an agent may place a call right now."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from .core import load_config, log_event


class CallBlocked(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _parse(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


def can_call(now: datetime, config: dict | None = None) -> tuple[bool, str]:
    """Return (allowed, reason). ``now`` must be timezone-aware."""
    cfg = config or load_config("calling_hours.yaml")
    local = now.astimezone(ZoneInfo(cfg.get("timezone", "Asia/Kolkata")))
    if cfg.get("block_sundays") and local.weekday() == 6:
        return False, "CALL_DAY_BLOCKED"
    start, end = _parse(cfg["start"]), _parse(cfg["end"])
    if not (start <= local.time() < end):
        return False, "CALL_WINDOW_CLOSED"
    return True, "OK"


def place_call(agent_id: int, account_id: int, now: datetime, config: dict | None = None) -> dict:
    allowed, reason = can_call(now, config)
    if not allowed:
        log_event("dialer", "call.blocked", agent_id=agent_id, account_id=account_id, code=reason)
        raise CallBlocked(reason, "Calls are only allowed inside the configured calling window")
    log_event("dialer", "call.placed", agent_id=agent_id, account_id=account_id)
    return {"status": "dialing", "agent_id": agent_id, "account_id": account_id}
