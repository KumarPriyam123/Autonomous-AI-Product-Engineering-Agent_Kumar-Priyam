"""Replay the scripted scenarios into the app database, for offline demos and screenshots.

    python -m app.demo.replay                    # all five scenarios
    python -m app.demo.replay dashboard emi      # some of them
    python -m app.demo.replay emi --forced-failure
    python -m app.demo.replay productivity conflict   # Scenarios 2 and 4 (product path)
    python -m app.demo.replay ownership          # all five, then the Phase 5 story (merge, validate, tickets,
                                                 # feedback, memory, follow-ups)

Each scenario becomes a normal case (opened by the scenario's requester) that the real
agent loop works on, with the model's decisions scripted (see ``scripted.py``). Use a
real Gemini key for genuine runs; this is only a stand-in when no key is available.
"""
from __future__ import annotations

import argparse

from sqlalchemy import select

from ..agent import actions
from ..agent.dispatch import run_sync
from ..core import audit, faults
from ..db import SessionLocal
from ..llm.fake import FakeProvider
from ..llm.router import LLMRouter, use_router
from ..models import Case, Message, User
from ..seed import seed_if_empty
from . import ownership_flow, product_flows, scripted


def open_case(text: str, email: str) -> int:
    db = SessionLocal()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one()
        case = Case(key=actions.next_case_key(db), title=text.split(".")[0][:120], requester_id=user.id)
        db.add(case)
        db.flush()
        db.add(Message(case_id=case.id, author_type="user", author_id=user.id, content=text))
        audit.record(db, action="case.created", actor_type="user", actor_id=user.id, case_id=case.id,
                     payload={"key": case.key, "title": case.title, "scripted": True})
        db.commit()
        return case.id
    finally:
        db.close()


ALL = ["dashboard", "productivity", "calling_hours", "conflict", "emi"]
EXTRA = ["ownership"]


def conflict_case_id() -> int:
    """Scenario 4 plays on the seeded CR-1004 case rather than opening a new one."""
    db = SessionLocal()
    try:
        return db.execute(select(Case).where(Case.key == "CR-1004")).scalar_one().id
    finally:
        db.close()


def start(name: str) -> int:
    """Open (or find) the scenario's case without running the agent. Returns the case id."""
    if name == "conflict":
        return conflict_case_id()
    if name == "productivity":
        return open_case(product_flows.SCENARIO_2_MESSAGE, "priya@credresolve.dev")
    text, email, _ = scripted.SCENARIOS[name]
    return open_case(text, email)


def play(name: str, cid: int, *, forced_failure: bool = False) -> None:
    """Run the scripted model turns of a scenario on a case opened by ``start``.

    Uses a per-thread router, so it is safe to call from a background thread while live
    runs use the real model.
    """
    if name == "conflict":
        product_flows.run_scenario_4()
        return
    if name == "productivity":
        product_flows.run_scenario_2(lambda _text, _email: cid)
        return
    _, _, build = scripted.SCENARIOS[name]
    items = build(cid, forced_failure=True) if (forced_failure and name == "emi") else build(cid)
    db = SessionLocal()
    if forced_failure:
        faults.set_flag(db, "force_test_failure", True)
        db.commit()
    try:
        with use_router(LLMRouter(FakeProvider(script=scripted.Steps(items)))):
            run_sync(cid, "message")
    finally:
        if forced_failure:
            faults.set_flag(db, "force_test_failure", False)
            db.commit()
        db.close()


def replay(name: str, *, forced_failure: bool = False) -> int:
    cid = start(name)
    play(name, cid, forced_failure=forced_failure)
    return cid


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenarios", nargs="*", help=f"any of: {', '.join(ALL + EXTRA)} (default: the five scenarios)")
    p.add_argument("--forced-failure", action="store_true", help="enable force_test_failure (EMI escalation)")
    args = p.parse_args()
    unknown = [s for s in args.scenarios if s not in ALL + EXTRA]
    if unknown:
        p.error(f"unknown scenario(s): {', '.join(unknown)}")
    seed_if_empty()
    names = [s for s in args.scenarios if s in ALL] or ALL
    for name in names:
        cid = replay(name, forced_failure=args.forced_failure)
        db = SessionLocal()
        case = db.get(Case, cid)
        print(f"{name}: {case.key} stage={case.stage} type={case.type}")
        db.close()
    if "ownership" in args.scenarios:
        for k, v in ownership_flow.run().items():
            print(f"ownership/{k}: {v}")


if __name__ == "__main__":
    main()
