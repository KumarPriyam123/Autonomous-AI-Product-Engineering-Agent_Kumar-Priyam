"""Ownership: the follow-up scheduler.

The agent owns a case until it is closed, so nothing may wait silently. Every ``tick``:

1. **Reconcile** follow-ups from case state (idempotent): a pending approval gets a ``chase_approval``,
   an unanswered agent question an ``ask_info``, a case in validating a ``validate_fix``, a case in
   tracking with open tickets a ``check_ticket``. The agent can add its own with ``schedule_followup``.
2. **Settle** pending follow-ups whose condition is met (approval decided, question answered...).
3. **Act** on due ones: remind the right person in-app (notification + a note in the case), then
   reschedule with exponential backoff. After ``max_attempts`` the follow-up *lapses* and is handed to a
   human role (or, for validation, the case is closed as "no response" and can be reopened).

A handler error counts as an attempt and is retried with the same backoff, so one bad row never stops
the loop. Timing lives in ``policy.yaml`` (``followups:``) and is hot-reloaded. Everything is
deterministic code: chasing people costs no model calls.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit, events, faults
from ..db import SessionLocal
from ..models import Approval, Case, Followup, Message, Ticket, User, utcnow
from . import actions, lifecycle
from .policy import get_policy

log = logging.getLogger("credresolve.followups")

DEFAULTS: dict[str, dict[str, Any]] = {
    "chase_approval": {"first_after_minutes": 240, "backoff": 2.0, "max_attempts": 3, "lapse_to_role": "pm"},
    "ask_info": {"first_after_minutes": 1440, "backoff": 2.0, "max_attempts": 2, "lapse_to_role": ""},
    "check_ticket": {"first_after_minutes": 1440, "backoff": 1.5, "max_attempts": 5, "lapse_to_role": "pm"},
    "validate_fix": {"first_after_minutes": 1440, "backoff": 2.0, "max_attempts": 2, "lapse_to_role": ""},
    "custom": {"first_after_minutes": 60, "backoff": 2.0, "max_attempts": 1, "lapse_to_role": ""},
}
KIND_LABEL = {"chase_approval": "Chase approval", "ask_info": "Missing information", "check_ticket": "Ticket check",
              "validate_fix": "Confirm it's solved", "custom": "Follow-up"}

Pending = dict[int, list[tuple[str, dict[str, Any]]]]


def config(kind: str) -> dict[str, Any]:
    over = ((get_policy().data.get("followups") or {}).get(kind) or {})
    return {**DEFAULTS.get(kind, DEFAULTS["custom"]), **over}


def _aware(dt: datetime | None) -> datetime | None:
    from datetime import UTC

    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def next_due(kind: str, attempts: int, now: datetime) -> datetime:
    c = config(kind)
    minutes = float(c["first_after_minutes"]) * float(c["backoff"]) ** max(0, attempts)
    return now + timedelta(minutes=minutes)


def schedule(db: Session, case: Case, *, kind: str, ref: str, target_user_id: int | None = None,
             target_role: str = "", message: str = "", due_in_minutes: float | None = None,
             created_by: str = "system", now: datetime | None = None) -> Followup | None:
    """Create a follow-up unless one already exists for (case, kind, ref) in any status."""
    exists = db.execute(select(Followup.id).where(Followup.case_id == case.id, Followup.kind == kind,
                                                  Followup.ref == ref)).first()
    if exists:
        return None
    now = now or utcnow()
    due = now + timedelta(minutes=due_in_minutes) if due_in_minutes is not None else next_due(kind, 0, now)
    f = Followup(case_id=case.id, kind=kind, ref=ref, target_user_id=target_user_id, target_role=target_role,
                 message=message, due_at=due, max_attempts=int(config(kind)["max_attempts"]),
                 created_by=created_by)
    db.add(f)
    db.flush()
    return f


# --------------------------------------------------------------------------- reconcile
def _last_message(db: Session, case_id: int) -> Message | None:
    return db.execute(select(Message).where(Message.case_id == case_id, Message.author_type != "system")
                      .order_by(Message.id.desc()).limit(1)).scalar_one_or_none()


def reconcile(db: Session, now: datetime | None = None) -> int:
    created = 0
    open_cases = db.execute(select(Case).where(Case.stage.notin_(["closed", "resolved"]))).scalars().all()
    for case in open_cases:
        for a in db.execute(select(Approval).where(Approval.case_id == case.id,
                                                   Approval.status == "pending")).scalars():
            created += bool(schedule(db, case, kind="chase_approval", ref=f"approval:{a.id}",
                                     target_role=a.requested_from_role, message=a.title, now=now))
        last = _last_message(db, case.id)
        if last and last.author_type == "agent" and (last.meta or {}).get("kind") == "question" \
                and not case.agent_busy:
            qs = "; ".join(q.get("text", "") for q in (last.meta or {}).get("questions", []))
            created += bool(schedule(db, case, kind="ask_info", ref=f"message:{last.id}",
                                     target_user_id=case.requester_id, message=qs, now=now))
        if case.stage == "validating":
            created += bool(schedule(db, case, kind="validate_fix", ref=f"validating:{case.reopen_count}",
                                     target_user_id=case.requester_id, now=now))
        if case.stage == "tracking":
            open_t = db.execute(select(Ticket.id).where(Ticket.case_id == case.id,
                                                        Ticket.status != "done")).first()
            if open_t:
                created += bool(schedule(db, case, kind="check_ticket", ref=f"tickets:{case.reopen_count}",
                                         target_role="engineer", now=now))
    return created


# --------------------------------------------------------------------------- conditions
def satisfied(db: Session, f: Followup, case: Case) -> str | None:
    """Why this follow-up is no longer needed, or None."""
    if case.stage in ("closed", "resolved"):
        return "case closed"
    kind, ref = f.kind, f.ref
    if kind == "chase_approval":
        a = db.get(Approval, int(ref.split(":")[1])) if ref.startswith("approval:") else None
        if not a or a.status != "pending":
            return f"approval {a.status if a else 'gone'}"
    elif kind == "ask_info":
        mid = int(ref.split(":")[1]) if ref.startswith("message:") else 0
        reply = db.execute(select(Message.id).where(Message.case_id == case.id, Message.id > mid,
                                                    Message.author_type == "user")).first()
        if reply:
            return "requester replied"
    elif kind == "validate_fix":
        if case.stage != "validating":
            return f"case moved to {case.stage}"
    elif kind == "check_ticket":
        rows = list(db.execute(select(Ticket).where(Ticket.case_id == case.id)).scalars())
        if rows and all(t.status == "done" for t in rows):
            return "all tickets done"
        if case.stage != "tracking":
            return f"case moved to {case.stage}"
    return None


# --------------------------------------------------------------------------- actions
def _names(db: Session, role: str) -> str:
    users = db.execute(select(User).where(User.role == role)).scalars().all()
    return ", ".join(u.name for u in users) or role


def _age(dt: datetime | None, now: datetime) -> str:
    dt = _aware(dt)
    if not dt:
        return ""
    mins = int((now - dt).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 1)} min"
    if mins < 60 * 48:
        return f"{mins // 60} h"
    return f"{mins // 1440} days"


def _note(db: Session, case: Case, text: str, f: Followup, emit, **meta: Any) -> None:
    actions.post_message(db, case, text, author_type="system",
                         meta={"kind": "followup", "followup_id": f.id, "followup_kind": f.kind,
                               "attempt": f.attempts, "max_attempts": f.max_attempts, **meta}, emit=emit)


def act(db: Session, f: Followup, case: Case, now: datetime, emit) -> str:
    """Do one attempt. Returns a short result string. Raises on handler failure (retried)."""
    if faults.is_enabled(db, "followup_error"):
        raise RuntimeError("notification channel unavailable (injected fault)")
    n, m = f.attempts, f.max_attempts
    tag = f"reminder {n} of {m}"
    if f.kind == "chase_approval":
        a = db.get(Approval, int(f.ref.split(":")[1]))
        who = _names(db, a.requested_from_role)
        actions.notify_role(db, case, a.requested_from_role, kind="followup",
                            title=f"Reminder: {case.key} is waiting for your decision",
                            body=f"{a.title} (asked {_age(a.created_at, now)} ago).")
        _note(db, case, f"Reminded {who} about the pending approval “{a.title}” ({tag}).", f, emit,
              target=who)
        return f"reminded {a.requested_from_role}"
    if f.kind == "ask_info":
        actions.notify_user(db, case, case.requester_id, kind="followup",
                            title=f"{case.key}: I still need an answer to continue", body=f.message[:300])
        actions.post_message(db, case, (
            "Just checking in: I still need your answer to the question above to move this forward"
            + (f" (“{f.message[:200]}”)." if f.message else ".")
            + " If it's easier, a rough answer is fine and I'll confirm the details myself."),
            meta={"kind": "followup", "followup_id": f.id, "followup_kind": f.kind, "attempt": n,
                  "max_attempts": m}, emit=emit)
        return "nudged requester"
    if f.kind == "validate_fix":
        actions.notify_user(db, case, case.requester_id, kind="followup",
                            title=f"{case.key}: is it solved?", body="Please confirm the fix works for you.")
        _note(db, case, f"Asked {case.requester.name} again to confirm whether it is solved ({tag}).", f, emit,
              target=case.requester.name)
        return "asked requester to validate"
    if f.kind == "check_ticket":
        rows = list(db.execute(select(Ticket).where(Ticket.case_id == case.id).order_by(Ticket.id)).scalars())
        counts: dict[str, int] = {}
        for t in rows:
            counts[t.status] = counts.get(t.status, 0) + 1
        blocked = [t for t in rows if t.status == "blocked"]
        # stale = no update since the previous check (first check: within one check interval)
        since = _aware(f.last_attempt_at) or now - timedelta(minutes=float(config(f.kind)["first_after_minutes"]))
        stale = [t for t in rows if t.status not in ("done", "blocked") and (_aware(t.updated_at) or since) <= since]
        summary = ", ".join(f"{v} {lifecycle.TICKET_LABEL[k].lower()}" for k, v in counts.items())
        if blocked:
            actions.notify_role(db, case, "pm", kind="followup", title=f"{case.key}: {len(blocked)} blocked ticket(s)",
                                body="; ".join(f"{t.key}: {t.blocked_reason}" for t in blocked))
        if stale:
            actions.notify_role(db, case, "engineer", kind="followup",
                                title=f"{case.key}: no movement on {', '.join(t.key for t in stale)}",
                                body="Update the ticket status or say what blocks it.")
        if blocked or stale:
            parts = [f"Checked delivery ({summary})."]
            if blocked:
                parts.append("Blocked: " + "; ".join(f"**{t.key}** ({t.blocked_reason})" for t in blocked)
                             + ". Flagged to the PM.")
            if stale:
                parts.append(f"No movement on {', '.join(t.key for t in stale)} since the last check; "
                             "asked engineering for an update.")
            _note(db, case, " ".join(parts), f, emit)
        return f"tickets: {summary}" + (f"; blocked {len(blocked)}" if blocked else "") + \
            (f"; stale {len(stale)}" if stale else "")
    # custom (scheduled by the agent)
    if f.target_user_id:
        actions.notify_user(db, case, f.target_user_id, kind="followup", title=f"{case.key}: follow-up",
                            body=f.message[:300])
    elif f.target_role:
        actions.notify_role(db, case, f.target_role, kind="followup", title=f"{case.key}: follow-up",
                            body=f.message[:300])
    actions.post_message(db, case, f.message or "Following up on this case.",
                         meta={"kind": "followup", "followup_id": f.id, "followup_kind": "custom",
                               "attempt": n, "max_attempts": m}, emit=emit)
    return "sent"


def lapse(db: Session, f: Followup, case: Case, emit) -> str:
    role = str(config(f.kind).get("lapse_to_role") or "")
    if f.kind == "validate_fix":
        lifecycle.close_case(db, case, summary=case.summary, outcome="no_response", emit=emit)
        return "closed: no response"
    if f.kind == "ask_info":
        _note(db, case, f"No answer after {f.max_attempts} reminders. I've paused this case; it picks up as soon as "
                        f"{case.requester.name} replies.", f, emit, lapsed=True)
        return "paused: waiting for requester"
    if role:
        actions.notify_role(db, case, role, kind="escalation", title=f"{case.key}: no response after "
                            f"{f.max_attempts} reminders", body=f"{KIND_LABEL.get(f.kind, f.kind)}: {f.message[:200]}")
        _note(db, case, f"Still waiting after {f.max_attempts} reminders, so I've flagged it to the "
                        f"{role.upper() if role == 'pm' else role} ({_names(db, role)}).", f, emit, lapsed=True)
        return f"handed to {role}"
    return "lapsed"


# --------------------------------------------------------------------------- the tick
def process(db: Session, *, now: datetime | None = None, force: bool = False,
            case_id: int | None = None) -> dict[str, Any]:
    """Reconcile, settle and act. ``force`` treats every pending follow-up as due (demo / ops button)."""
    now = now or utcnow()
    pending: Pending = {}

    def emitter(cid: int) -> Callable[[str, dict[str, Any]], None]:
        return lambda ev, data: pending.setdefault(cid, []).append((ev, data))

    stats = {"created": reconcile(db, now), "settled": 0, "acted": 0, "lapsed": 0, "errors": 0}
    db.commit()
    q = select(Followup.id).where(Followup.status == "pending").order_by(Followup.due_at)
    if case_id:
        q = q.where(Followup.case_id == case_id)
    for fid in db.execute(q).scalars().all():
        f = db.get(Followup, fid)
        case = db.get(Case, f.case_id)
        why = satisfied(db, f, case)
        if why:
            f.status, f.result = ("cancelled" if why == "case closed" else "done"), why
            stats["settled"] += 1
            db.commit()
            continue
        if not force and _aware(f.due_at) > now:
            continue
        em = emitter(case.id)
        try:
            if f.attempts >= f.max_attempts:
                f.result, f.status = lapse(db, f, case, em), "lapsed"
                stats["lapsed"] += 1
                audit.record(db, action="followup.lapsed", actor_type="system", case_id=case.id,
                             payload={"followup": f.id, "kind": f.kind, "result": f.result})
            else:
                f.attempts += 1
                f.result = act(db, f, case, now, em)
                f.last_attempt_at = now
                f.due_at = next_due(f.kind, f.attempts, now)
                if f.kind == "custom" and f.attempts >= f.max_attempts:
                    f.status = "done"
                stats["acted"] += 1
                audit.record(db, action="followup.sent", actor_type="system", case_id=case.id,
                             payload={"followup": f.id, "kind": f.kind, "attempt": f.attempts,
                                      "result": f.result})
            db.commit()
        except Exception as exc:  # counted as an attempt and retried at the next backoff step
            log.exception("follow-up %s failed", fid)
            db.rollback()
            pending.pop(case.id, None)
            f = db.get(Followup, fid)
            f.attempts += 1
            f.last_attempt_at = now
            f.due_at = next_due(f.kind, f.attempts, now)
            f.result = f"error: {type(exc).__name__}: {exc}"[:300]
            stats["errors"] += 1
            db.commit()
            continue
        for ev, data in pending.pop(case.id, []):
            events.publish(events.channel_for_case(case.id), ev, data)
        events.publish(events.channel_for_case(case.id), "followups.updated", {"followup_id": fid})
    return stats


def tick(*, force: bool = False) -> dict[str, Any]:
    db = SessionLocal()
    try:
        return process(db, force=force)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
