"""Case lifecycle after the work is done: tickets, merged fixes, validation, close and reopen.

Shared by the agent tools (``tools/ownership.py``), the human endpoints (``api/ownership.py``),
the GitHub webhook and the follow-up scheduler, so every path writes the same rows,
messages, notifications and audit entries.

Rules enforced here (not left to the model):
- only the requester (or an admin) confirms that a problem is solved; the agent may close a case only
  by citing the requester's own message;
- "not solved" always reopens with the reason recorded as a fact, and the case goes back to the stage
  that can act on it (investigating for bugs and config, product for features);
- a ticket cannot be marked done while a ticket it depends on is not done; a blocked ticket needs a reason;
- when every ticket of a case is done, or its fix PR is merged, the case moves to validating and the
  requester is asked to confirm in their own terms.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Case, Feedback, FixAttempt, Followup, Message, Ticket, User, utcnow
from . import actions, learning
from .actions import Emit

TICKET_STATUSES = ["todo", "in_progress", "blocked", "in_review", "done"]
TICKET_LABEL = {"todo": "To do", "in_progress": "In progress", "blocked": "Blocked", "in_review": "In review",
                "done": "Done"}
REOPEN_STAGE = {"bug": "investigating", "config": "investigating", "feature": "product", "enhancement": "product",
                "duplicate": "intake", "unknown": "intake"}
OPEN_STAGES_FOR_VALIDATION = {"tracking", "fixing", "investigating", "product", "awaiting_approval", "escalated"}
TICKET_REF = re.compile(r"\bENG-\d+\b", re.I)


def _emit_case(case: Case, emit: Emit | None) -> None:
    if emit:
        emit("case.updated", actions.case_payload(case))


def cancel_followups(db: Session, case: Case, *, kinds: set[str] | None = None, why: str = "") -> int:
    rows = db.execute(select(Followup).where(Followup.case_id == case.id, Followup.status == "pending")).scalars()
    n = 0
    for f in rows:
        if kinds is None or f.kind in kinds:
            f.status, f.result = "cancelled", why or f.result
            n += 1
    return n


# --------------------------------------------------------------------------- validation
def move_to_validating(db: Session, case: Case, *, reason: str, emit: Emit | None = None,
                       ask: str | None = None) -> bool:
    """Ask the requester to confirm the outcome. Returns False when the case is not in a stage that can validate."""
    if case.stage not in OPEN_STAGES_FOR_VALIDATION:
        return False
    before = case.stage
    case.stage = "validating"
    first = db.execute(select(Message).where(Message.case_id == case.id, Message.author_type == "user")
                       .order_by(Message.id).limit(1)).scalar_one_or_none()
    example = ""
    if first:
        snippet = first.content.strip().splitlines()[0]
        example = f' You first wrote: "{snippet[:160]}{"..." if len(snippet) > 160 else ""}".'
    ask = ask or (f"Could you check it on your side, ideally with the same example you started with?{example} "
                  "Tell me with **Solved** or **Not solved** below, or just reply in your own words.")
    actions.post_message(db, case, f"{reason}\n\n{ask}",
        meta={"kind": "validation_request", "stage_from": before}, emit=emit)
    actions.notify_user(db, case, case.requester_id, kind="validation",
                        title=f"{case.key}: please confirm the fix works", body=reason[:300])
    audit.record(db, action="case.validating", actor_type="system", case_id=case.id,
                 payload={"from": before, "reason": reason[:300]})
    _emit_case(case, emit)
    return True


def close_case(db: Session, case: Case, *, summary: str, outcome: str, actor: User | None = None,
               emit: Emit | None = None) -> None:
    """outcome: confirmed (requester said solved) | no_response (validation lapsed) | admin."""
    if case.stage == "closed":
        raise ValueError("The case is already closed.")
    before = case.stage
    case.stage = "closed"
    case.closed_at = utcnow()
    cancel_followups(db, case, why="case closed")
    who = actor.name if actor else "CredResolve"
    text = {"confirmed": f"{who} confirmed the problem is solved. Case closed.",
            "no_response": "No reply after the validation reminders, so I closed the case. Reopen it any time "
                           "if the problem is back.",
            }.get(outcome, f"{who} closed the case.")
    actions.post_message(db, case, text, author_type="system",
                         meta={"kind": "case_closed", "outcome": outcome, "summary": summary,
                               "actor_name": who, "stage_from": before}, emit=emit)
    learning.record_resolution(db, case, summary=summary, outcome=outcome)
    audit.record(db, action="case.closed", actor_type="user" if actor else "system",
                 actor_id=actor.id if actor else "", case_id=case.id,
                 payload={"outcome": outcome, "from": before, "summary": summary[:500]})
    _emit_case(case, emit)


def reopen_case(db: Session, case: Case, *, reason: str, actor: User | None = None, source_ref: str = "",
                emit: Emit | None = None) -> str:
    """Back to the stage that can act on it, with the reason as a fact the agent must address."""
    reason = reason.strip()
    if len(reason) < 3:
        raise ValueError("Say what is still wrong (a reason is required to reopen).")
    if case.stage not in ("validating", "closed", "resolved"):
        raise ValueError(f"Only a case being validated or closed can be reopened (stage is {case.stage}).")
    before = case.stage
    case.reopen_count += 1
    case.closed_at = None
    case.stage = REOPEN_STAGE.get(case.type, "intake")
    cancel_followups(db, case, kinds={"validate_fix"}, why="reopened")
    actions.record_fact(db, case, key="not_solved_reason", value=reason, confidence=1.0, source_type="human",
                        source_ref=source_ref or (f"user:{actor.id}" if actor else "agent"))
    who = actor.name if actor else "The requester"
    actions.post_message(db, case, f"{who} says it is not solved: “{reason}”. Reopened.",
                         author_type="system",
                         meta={"kind": "case_reopened", "reason": reason, "actor_name": who, "stage_from": before,
                               "stage_to": case.stage, "reopen_count": case.reopen_count}, emit=emit)
    audit.record(db, action="case.reopened", actor_type="user" if actor else "agent",
                 actor_id=actor.id if actor else "", case_id=case.id,
                 payload={"reason": reason[:500], "from": before, "to": case.stage})
    _emit_case(case, emit)
    return case.stage


def validate(db: Session, case: Case, user: User, *, solved: bool, comment: str = "",
             emit: Emit | None = None) -> str:
    """The requester's verdict. Returns the new stage."""
    if user.id != case.requester_id and user.role != "admin":
        raise PermissionError("Only the person who raised the case can confirm whether it is solved.")
    if case.stage not in ("validating", "resolved", "closed"):
        raise ValueError("Nothing is waiting for confirmation on this case yet; add what is wrong as a message.")
    if solved and case.stage == "closed":
        raise ValueError("The case is already closed.")
    if comment.strip():
        actions.post_message(db, case, comment.strip(), author_type="user", author_id=user.id, emit=emit)
    db.add(Feedback(case_id=case.id, target_type="case", target_id=case.id, user_id=user.id,
                    verdict="up" if solved else "down", correction="" if solved else comment.strip()))
    if solved:
        close_case(db, case, summary=comment.strip() or case.summary, outcome="confirmed", actor=user, emit=emit)
    else:
        reopen_case(db, case, reason=comment or "Not solved (no detail given)", actor=user,
                    source_ref=f"user:{user.id}", emit=emit)
    return case.stage


# --------------------------------------------------------------------------- tickets
def ticket_dependencies(db: Session, t: Ticket) -> list[Ticket]:
    return [x for x in (db.get(Ticket, i) for i in t.depends_on or []) if x]


def update_ticket(db: Session, t: Ticket, *, status: str | None = None, blocked_reason: str | None = None,
                  assignee_id: int | None = None, external_ref: str | None = None, actor_name: str,
                  actor_type: str = "user", actor_id: int | str = "", emit: Emit | None = None) -> Ticket:
    case = db.get(Case, t.case_id)
    before = t.status
    if status is not None:
        if status not in TICKET_STATUSES:
            raise ValueError(f"Unknown status '{status}'. Use one of: {', '.join(TICKET_STATUSES)}.")
        if status == "blocked" and not (blocked_reason or "").strip():
            raise ValueError("Say what blocks the ticket (blocked_reason).")
        if status == "done":
            waiting = [d for d in ticket_dependencies(db, t) if d.status != "done"]
            if waiting:
                raise ValueError(f"{t.key} depends on " + ", ".join(f"{d.key} ({TICKET_LABEL[d.status].lower()})"
                                                                    for d in waiting) + " which is not done yet.")
        t.status = status
        t.blocked_reason = (blocked_reason or "").strip() if status == "blocked" else ""
    elif blocked_reason is not None and t.status == "blocked":
        t.blocked_reason = blocked_reason.strip()
    if assignee_id is not None:
        t.assignee_id = assignee_id or None
    if external_ref is not None:
        t.external_ref = external_ref.strip()
    t.updated_at = utcnow()
    db.flush()

    if t.status != before:
        text = f"**{t.key}** moved from {TICKET_LABEL[before]} to {TICKET_LABEL[t.status]}"
        if t.status == "blocked":
            text += f": {t.blocked_reason}"
        actions.post_message(db, case, text, author_type="system", meta={
            "kind": "ticket_update", "ticket_id": t.id, "ticket_key": t.key, "title": t.title, "from": before,
            "to": t.status, "blocked_reason": t.blocked_reason, "actor_name": actor_name}, emit=emit)
        if t.status == "blocked":
            actions.notify_role(db, case, "pm", kind="ticket", title=f"{t.key} is blocked ({case.key})",
                                body=t.blocked_reason)
        audit.record(db, action="ticket.updated", actor_type=actor_type, actor_id=actor_id, case_id=case.id,
                     payload={"ticket": t.key, "from": before, "to": t.status, "blocked_reason": t.blocked_reason})
        if emit:
            emit("product", {"case_id": case.id, "what": "ticket"})
        maybe_all_done(db, case, emit=emit)
    return t


def maybe_all_done(db: Session, case: Case, *, emit: Emit | None = None) -> bool:
    rows = list(db.execute(select(Ticket).where(Ticket.case_id == case.id)).scalars())
    if not rows or any(r.status != "done" for r in rows) or case.stage != "tracking":
        return False
    keys = ", ".join(r.key for r in rows)
    return move_to_validating(db, case, emit=emit, reason=(
        f"All {len(rows)} ticket{'s' if len(rows) > 1 else ''} for this request ({keys}) are done."))


# --------------------------------------------------------------------------- pull requests
def pr_event(db: Session, *, action: str, merged: bool, branch: str, url: str, title: str = "",
             actor_name: str = "GitHub", emit_for: dict[int, list[tuple[str, dict[str, Any]]]] | None = None
             ) -> dict[str, Any]:
    """A pull request was opened / closed / merged (GitHub webhook or a manual mark).

    Matches a fix attempt by branch or URL, and tickets by ENG-123 references in the branch or title.
    ``emit_for`` collects live events per case id; the caller publishes them after commit.
    """
    emit_for = emit_for if emit_for is not None else {}

    def emitter(case_id: int) -> Emit:
        return lambda ev, data: emit_for.setdefault(case_id, []).append((ev, data))

    out: dict[str, Any] = {"fix_attempt": None, "tickets": [], "cases": []}
    attempt = None
    if branch:
        attempt = db.execute(select(FixAttempt).where(FixAttempt.branch == branch)
                             .order_by(FixAttempt.id.desc())).scalars().first()
    if attempt is None and url:
        attempt = db.execute(select(FixAttempt).where(FixAttempt.pr_url == url)).scalars().first()

    if attempt is not None and action == "closed":
        case = db.get(Case, attempt.case_id)
        em = emitter(case.id)
        link = f"[the pull request]({url or attempt.pr_url})" if (url or attempt.pr_url) else "the fix"
        if merged:
            attempt.status = "merged"
            audit.record(db, action="fix.merged", actor_type="system", case_id=case.id,
                         payload={"attempt": attempt.attempt_no, "branch": branch, "by": actor_name})
            if case.stage in ("fixing", "investigating"):
                case.stage = "tracking"
            move_to_validating(db, case, emit=em, reason=(
                f"{actor_name} merged {link} for attempt {attempt.attempt_no}, so the fix is in."))
        else:
            attempt.status = "abandoned"
            actions.post_message(db, case, (
                f"{link.capitalize() if link.startswith('the') else link} was closed without merging. "
                "An engineer needs to decide the next step; I've let them know."), author_type="system",
                meta={"kind": "pr_closed", "attempt_id": attempt.id, "actor_name": actor_name}, emit=em)
            actions.notify_role(db, case, "engineer", kind="fix", title=f"{case.key}: fix PR closed without merge",
                                body=url or attempt.branch)
            audit.record(db, action="fix.pr_closed", actor_type="system", case_id=case.id,
                         payload={"attempt": attempt.attempt_no, "branch": branch})
        em("fix_attempt", {"id": attempt.id, "status": attempt.status})
        out["fix_attempt"] = attempt.id
        out["cases"].append(case.key)

    refs = {r.upper() for r in TICKET_REF.findall(f"{branch} {title}")}
    for key in sorted(refs):
        t = db.execute(select(Ticket).where(Ticket.key == key)).scalar_one_or_none()
        if not t:
            continue
        target = {"opened": "in_review", "reopened": "in_review", "ready_for_review": "in_review"}.get(action)
        if action == "closed":
            target = "done" if merged else "in_progress"
        if not target or t.status == target:
            continue
        try:
            update_ticket(db, t, status=target, actor_name=actor_name, actor_type="system",
                          emit=emitter(t.case_id))
            out["tickets"].append({"key": t.key, "status": target})
        except ValueError as exc:  # e.g. a dependency is not done: record, don't fail the webhook
            out["tickets"].append({"key": t.key, "error": str(exc)})
    return out
