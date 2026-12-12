"""Scripted Phase 5 story on top of the replayed scenarios (no model calls).

    python -m app.demo.replay dashboard productivity calling_hours conflict emi ownership

People act through the same functions the API uses: an engineer marks the dashboard fix merged
(the GitHub webhook path), the requester confirms it is solved, engineers move tickets (one gets
blocked), a PM corrects an agent message (it becomes a lesson), Rahul's report preference is
remembered, and the follow-up scheduler runs once so its reminders are visible.
"""
from __future__ import annotations

from sqlalchemy import select

from ..agent import followups, learning, lifecycle
from ..db import SessionLocal
from ..models import Case, FixAttempt, Message, Ticket, User


def _case(db, title_start: str) -> Case | None:
    return db.execute(select(Case).where(Case.title.like(f"{title_start}%")).order_by(Case.id.desc())).scalars().first()


def _user(db, name: str) -> User:
    return db.execute(select(User).where(User.email == f"{name}@credresolve.dev")).scalar_one()


def run() -> dict[str, str]:
    db = SessionLocal()
    out: dict[str, str] = {}
    try:
        vikram, priya, ananya = _user(db, "vikram"), _user(db, "priya"), _user(db, "ananya")

        dash = _case(db, "Dashboard collected amount")
        if dash:
            fix = db.execute(select(FixAttempt).where(FixAttempt.case_id == dash.id,
                                                      FixAttempt.status.in_(["pr_open", "pr_local"]))).scalars().first()
            if fix:
                lifecycle.pr_event(db, action="closed", merged=True, branch=fix.branch, url=fix.pr_url,
                                   actor_name=vikram.name)
                db.commit()
                lifecycle.validate(db, dash, priya, solved=True, comment=(
                    "Checked 10 Dec again: the dashboard shows the same total as the Finance ledger now. Thanks!"))
                db.commit()
                agent_msg = db.execute(select(Message).where(Message.case_id == dash.id,
                                                             Message.author_type == "agent")).scalars().first()
                if agent_msg:
                    learning.record_feedback(db, priya, dash, target_type="message", target_id=agent_msg.id,
                                             verdict="up")
            out["dashboard"] = dash.stage

        prod = _case(db, "We need AI to improve agent productivity")
        if prod:
            ts = {t.title.split()[0].lower(): t for t in db.execute(select(Ticket).where(Ticket.case_id == prod.id)
                                                                     .order_by(Ticket.id)).scalars()}
            order = list(ts.values())
            if len(order) >= 3:
                lifecycle.update_ticket(db, order[0], status="in_progress", actor_name=vikram.name)
                lifecycle.update_ticket(db, order[0], status="done", actor_name=vikram.name)
                lifecycle.update_ticket(db, order[1], status="in_progress", actor_name=vikram.name)
                lifecycle.update_ticket(db, order[2], status="blocked", actor_name=vikram.name, blocked_reason=(
                    "Waiting for Compliance to review AI-drafted notes before the Pune pilot."))
            msgs = db.execute(select(Message).where(Message.case_id == prod.id, Message.author_type == "agent")
                              .order_by(Message.id)).scalars().all()
            if msgs:
                learning.record_feedback(db, ananya, prod, target_type="message", target_id=msgs[0].id, verdict="down",
                                         correction=("For 'we need AI' requests, pull the after-call-work time study "
                                                     "before the first question, and quote its numbers back."))
            db.commit()
            out["productivity"] = prod.stage

        export = _case(db, "Daily collection report export")
        if export:
            t = db.execute(select(Ticket).where(Ticket.case_id == export.id, Ticket.status == "in_progress")
                           ).scalars().first()
            if t:
                lifecycle.pr_event(db, action="opened", merged=False, branch=f"feature/{t.key.lower()}-csv-export",
                                   url="", title=f"{t.key}: nightly CSV export job", actor_name=vikram.name)
            rahul_msg = db.execute(select(Message).where(Message.case_id == export.id,
                                                         Message.author_id == export.requester_id)
                                   .order_by(Message.id)).scalars().first()
            if rahul_msg:
                learning.remember(db, export, key="reconciliation_system", value="Tally (daily reconciliation)",
                                  source_message_id=rahul_msg.id)
                learning.remember(db, export, key="preferred_format",
                                  value="Files he can open in Excel; one row per payment", source_message_id=rahul_msg.id)
            db.commit()
            out["conflict"] = export.stage
    finally:
        db.close()
    out["followups"] = str(followups.tick(force=True))
    return out
