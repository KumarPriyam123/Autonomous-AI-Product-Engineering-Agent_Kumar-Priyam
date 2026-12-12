"""Demo mode: start any of the five assignment scenarios with one click.

Two ways to run a scenario:

* ``live``   - opens the case as the scenario's requester and hands it to the real agent
               (Gemini). Only offered when a model key is configured.
* ``replay`` - plays the scripted model decisions from ``app/demo`` through the real loop,
               policy engine and tools, paced so a viewer can watch each step arrive. Works
               without a key; it is a stand-in for showing the product, never an eval result.

Every start is audited (``demo.started``), which is also how the panel finds the latest
case for each scenario.
"""
from __future__ import annotations

import logging
import threading
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agent.dispatch import dispatch
from ..config import get_settings
from ..core import audit
from ..core.security import require
from ..db import get_db
from ..demo import product_flows, replay, scripted
from ..models import AuditLog, Case, CaseParticipant, Conflict, Message, User

log = logging.getLogger("credresolve.demo")
router = APIRouter(prefix="/api/demo", tags=["demo"])
DB = Annotated[Session, Depends(get_db)]

# Seconds between scripted model turns in the in-app replay (the CLI replays instantly).
REPLAY_PACE_S = 0.9

SCENARIOS: list[dict] = [
    {
        "id": "dashboard", "number": 1, "title": "Dashboard shows wrong numbers",
        "kind": "bug", "requester": "priya@credresolve.dev",
        "message": scripted.SCENARIO_1_MESSAGE,
        "proves": ["Asks only what logs and data can't answer", "Reproduces against the ledger with read-only SQL",
                   "Finds the root cause in code, fixes it, tests pass, opens a PR"],
    },
    {
        "id": "productivity", "number": 2, "title": "A vague “use AI” request",
        "kind": "feature", "requester": "priya@credresolve.dev",
        "message": product_flows.SCENARIO_2_MESSAGE,
        "proves": ["Challenges a vague ask before proposing solutions", "Offers a no-AI alternative first",
                   "Writes a PRD, gets sign-off, creates tickets"],
    },
    {
        "id": "calling_hours", "number": 3, "title": "The dialer is “broken” after 7 PM",
        "kind": "config", "requester": "priya@credresolve.dev",
        "message": scripted.SCENARIO_3_MESSAGE,
        "proves": ["Starts as a bug, then reclassifies with reasons", "Finds the config change and the RBI rule",
                   "No code change: explains and asks the requester to confirm"],
    },
    {
        "id": "conflict", "number": 4, "title": "Finance and Ops want different reports",
        "kind": "enhancement", "requester": "priya@credresolve.dev",
        "message": product_flows.SCENARIO_4_MESSAGE,
        "proves": ["Detects a clash with an agreed decision on CR-1004", "Keeps Finance's decision in force",
                   "PM resolves, PRD v3 is approved, one new ticket"],
    },
    {
        "id": "emi", "number": 5, "title": "EMI schedule is short by a paisa",
        "kind": "bug", "requester": "rahul@credresolve.dev",
        "message": scripted.SCENARIO_5_MESSAGE,
        "proves": ["First fix fails a property test, agent learns from it", "Second attempt passes all tests",
                   "Opens the PR and stays on the case until merged"],
    },
]
BY_ID = {s["id"]: s for s in SCENARIOS}

_busy: set[str] = set()
_busy_lock = threading.Lock()


class StartIn(BaseModel):
    mode: Literal["live", "replay"] = "replay"


def _live_available() -> bool:
    s = get_settings()
    return s.llm_provider == "gemini" and bool(s.gemini_api_key)


def _latest_runs(db: Session) -> dict[str, dict]:
    rows = db.execute(select(AuditLog).where(AuditLog.action == "demo.started").order_by(AuditLog.id.desc())
                      .limit(200)).scalars()
    out: dict[str, dict] = {}
    for a in rows:
        sid = (a.payload or {}).get("scenario")
        if sid in BY_ID and sid not in out and a.case_id:
            case = db.get(Case, a.case_id)
            if case:
                out[sid] = {"case_id": case.id, "case_key": case.key, "stage": case.stage, "type": case.type,
                            "agent_busy": case.agent_busy, "mode": a.payload.get("mode"),
                            "started_at": a.created_at.isoformat()}
    return out


def _conflict_played(db: Session, case_id: int) -> bool:
    return (db.execute(select(func.count()).select_from(Conflict).where(Conflict.case_id == case_id)).scalar() or 0) > 0


@router.get("/scenarios")
def list_scenarios(db: DB, user: Annotated[User, Depends(require("case.create"))]) -> dict:
    runs = _latest_runs(db)
    people = {u.email: u for u in db.execute(select(User)).scalars()}
    items = []
    for s in SCENARIOS:
        r = people.get(s["requester"])
        items.append({
            **{k: s[k] for k in ("id", "number", "title", "kind", "message", "proves")},
            "requester": {"name": r.name, "title": r.title, "avatar_color": r.avatar_color, "team": r.team} if r else None,
            "latest": runs.get(s["id"]),
            "running": s["id"] in _busy,
        })
    return {"live_available": _live_available(), "replay_pace_s": REPLAY_PACE_S, "scenarios": items}


def _watch(db: Session, case_id: int, user: User) -> None:
    """Let whoever started the demo follow the case, whatever their role."""
    case = db.get(Case, case_id)
    if case and case.requester_id != user.id and not db.execute(
            select(CaseParticipant).where(CaseParticipant.case_id == case_id, CaseParticipant.user_id == user.id)
    ).first():
        db.add(CaseParticipant(case_id=case_id, user_id=user.id, role_on_case="observer"))


def _replay_in_background(sid: str, cid: int) -> None:
    def work() -> None:
        scripted.set_pace(REPLAY_PACE_S)
        try:
            replay.play(sid, cid)
        except Exception:
            log.exception("demo replay %s failed", sid)
        finally:
            scripted.set_pace(0)
            with _busy_lock:
                _busy.discard(sid)

    threading.Thread(target=work, name=f"demo-{sid}", daemon=True).start()


@router.post("/scenarios/{sid}/start")
def start_scenario(sid: str, body: StartIn, db: DB, user: Annotated[User, Depends(require("case.create"))]) -> dict:
    s = BY_ID.get(sid)
    if not s:
        raise HTTPException(404, "Unknown scenario")
    if body.mode == "live" and not _live_available():
        raise HTTPException(409, "Live runs need GEMINI_API_KEY. Use the scripted replay instead.")
    with _busy_lock:
        if sid in _busy:
            raise HTTPException(409, "This scenario is already playing. Open its case to watch.")
        _busy.add(sid)
    try:
        if sid == "conflict":
            cid = replay.conflict_case_id()
            if _conflict_played(db, cid):
                with _busy_lock:
                    _busy.discard(sid)
                _watch(db, cid, user)
                db.commit()
                return {"case_id": cid, "mode": body.mode, "already_played": True}
        if body.mode == "replay":
            cid = replay.start(sid)
        elif sid == "conflict":
            requester = db.execute(select(User).where(User.email == s["requester"])).scalar_one()
            db.add(Message(case_id=cid, author_type="user", author_id=requester.id, content=s["message"]))
        else:
            cid = replay.open_case(s["message"], s["requester"])
        db.expire_all()
        _watch(db, cid, user)
        audit.record(db, action="demo.started", actor_type="user", actor_id=user.id, case_id=cid,
                     payload={"scenario": sid, "mode": body.mode})
        db.commit()
    except Exception:
        with _busy_lock:
            _busy.discard(sid)
        raise

    if body.mode == "replay":
        _replay_in_background(sid, cid)
    else:
        with _busy_lock:
            _busy.discard(sid)
        dispatch(cid, "message")
    return {"case_id": cid, "mode": body.mode, "already_played": False}

