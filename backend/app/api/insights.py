"""Insights: how well the agent is doing, computed from the cases, the trace and the feedback tables."""
from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.security import require
from ..db import get_db
from ..models import AgentStep, Case, Classification, Feedback, Followup, KnowledgeItem, Message, User

router = APIRouter(prefix="/api", tags=["insights"])
DB = Annotated[Session, Depends(get_db)]


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


def _rate(num: int, den: int) -> dict[str, Any]:
    return {"value": round(num / den, 4) if den else None, "num": num, "den": den}


@router.get("/insights")
def insights(db: DB, user: Annotated[User, Depends(require("metrics.read"))], days: int = 14) -> dict:
    now = datetime.now(UTC)
    cases = list(db.execute(select(Case)).scalars())
    steps = list(db.execute(select(AgentStep)).scalars())
    cls = list(db.execute(select(Classification)).scalars())
    feedback = list(db.execute(select(Feedback)).scalars())
    fus = list(db.execute(select(Followup)).scalars())
    first_agent: dict[int, datetime] = {}
    for m in db.execute(select(Message).where(Message.author_type == "agent").order_by(Message.id)).scalars():
        first_agent.setdefault(m.case_id, _aware(m.created_at))

    closed_ok = [c for c in cases if c.stage == "closed" and c.closed_at]
    confirmed_ids = {f.case_id for f in feedback if f.target_type == "case" and f.verdict == "up"}
    confirmed = [c for c in closed_ok if c.id in confirmed_ids]
    ttr_h = [(_aware(c.closed_at) - _aware(c.created_at)).total_seconds() / 3600 for c in closed_ok]
    first_resp_s = [(first_agent[c.id] - _aware(c.created_at)).total_seconds() for c in cases if c.id in first_agent]

    classified = {x.case_id for x in cls}
    overridden = {x.case_id for x in cls if x.decided_by == "human"}
    reclassified = {x.case_id for x in cls if x.version > 1 and x.decided_by == "agent"}
    reached_validation = [c for c in cases if c.stage in ("validating", "closed") or c.reopen_count]
    reopened = [c for c in cases if c.reopen_count]

    by_case: dict[int, dict[str, Any]] = {}
    for s in steps:
        d = by_case.setdefault(s.case_id, {"llm_calls": 0, "tool_calls": 0, "llm_ms": [], "tool_ms": [],
                                           "denied": 0, "errors": 0})
        if s.kind == "llm":
            d["llm_calls"] += 1
            d["llm_ms"].append(s.latency_ms)
        elif s.kind == "tool":
            d["tool_calls"] += 1
            d["tool_ms"].append(s.latency_ms)
        if s.result_status == "denied":
            d["denied"] += 1
        if s.result_status in ("error", "malformed"):
            d["errors"] += 1
    llm_ms = [s.latency_ms for s in steps if s.kind == "llm"]
    tool_ms = [s.latency_ms for s in steps if s.kind == "tool"]
    costs = [c.cost_usd for c in cases]

    start = (now - timedelta(days=days - 1)).date()
    series = []
    for i in range(days):
        day = start + timedelta(days=i)
        series.append({
            "date": day.isoformat(),
            "opened": sum(1 for c in cases if _aware(c.created_at).date() == day),
            "closed": sum(1 for c in closed_ok if _aware(c.closed_at).date() == day),
        })

    rows = []
    for c in sorted(cases, key=lambda x: x.id, reverse=True):
        d = by_case.get(c.id, {"llm_calls": 0, "tool_calls": 0, "llm_ms": [], "tool_ms": [], "denied": 0,
                               "errors": 0})
        end = _aware(c.closed_at) or now
        rows.append({
            "id": c.id, "key": c.key, "title": c.title, "type": c.type, "stage": c.stage,
            "cost_usd": round(c.cost_usd, 4), "tokens": c.tokens_in + c.tokens_out,
            "llm_calls": d["llm_calls"], "tool_calls": d["tool_calls"], "denied": d["denied"], "errors": d["errors"],
            "avg_llm_ms": round(sum(d["llm_ms"]) / len(d["llm_ms"])) if d["llm_ms"] else None,
            "hours_open": round((end - _aware(c.created_at)).total_seconds() / 3600, 2),
            "reopened": c.reopen_count, "overridden": c.id in overridden,
            "first_response_s": round((first_agent[c.id] - _aware(c.created_at)).total_seconds(), 1)
            if c.id in first_agent else None,
        })

    votes = Counter(f.verdict for f in feedback if f.target_type in ("message", "classification"))
    return {
        "generated_at": now.isoformat(),
        "totals": {
            "cases": len(cases), "open": sum(1 for c in cases if c.stage not in ("closed", "resolved")),
            "closed": len(closed_ok), "escalated": sum(1 for c in cases if c.stage == "escalated"),
            "validating": sum(1 for c in cases if c.stage == "validating"),
            "cost_usd": round(sum(costs), 4), "tokens": sum(c.tokens_in + c.tokens_out for c in cases),
            "llm_calls": len(llm_ms), "tool_calls": len(tool_ms),
        },
        "rates": {
            "resolution": _rate(len(closed_ok), len(cases)),
            "confirmed_by_requester": _rate(len(confirmed), len(closed_ok)),
            "override": _rate(len(overridden), len(classified)),
            "self_reclassification": _rate(len(reclassified), len(classified)),
            "reopen": _rate(len(reopened), len(reached_validation)),
        },
        "time": {
            "median_hours_to_resolve": round(median(ttr_h), 2) if ttr_h else None,
            "p90_hours_to_resolve": round(_pct(ttr_h, 0.9), 2) if ttr_h else None,
            "median_first_response_s": round(median(first_resp_s), 1) if first_resp_s else None,
        },
        "cost": {
            "avg_per_case_usd": round(sum(costs) / len(costs), 4) if costs else None,
            "max_per_case_usd": round(max(costs), 4) if costs else None,
        },
        "latency": {
            "llm_p50_ms": _pct(llm_ms, 0.5), "llm_p95_ms": _pct(llm_ms, 0.95),
            "tool_p50_ms": _pct(tool_ms, 0.5), "tool_p95_ms": _pct(tool_ms, 0.95),
        },
        "learning": {
            "thumbs_up": votes.get("up", 0), "thumbs_down": votes.get("down", 0),
            "corrections": votes.get("correction", 0) + sum(1 for f in feedback if f.target_type == "classification"
                                                            and f.verdict == "correction"),
            "lessons": len(list(db.execute(select(KnowledgeItem.id).where(KnowledgeItem.kind == "lesson")))),
            "resolved_cases": len(list(db.execute(select(KnowledgeItem.id)
                                                  .where(KnowledgeItem.kind == "resolved_case")))),
            "remembered_facts": sum(len(u.profile or {}) for u in db.execute(select(User)).scalars()),
        },
        "followups": {
            "sent": sum(f.attempts for f in fus), "pending": sum(1 for f in fus if f.status == "pending"),
            "settled": sum(1 for f in fus if f.status == "done"), "lapsed": sum(1 for f in fus if f.status == "lapsed"),
        },
        "by_type": dict(Counter(c.type for c in cases)),
        "by_stage": dict(Counter(c.stage for c in cases)),
        "series": series,
        "cases": rows,
    }
