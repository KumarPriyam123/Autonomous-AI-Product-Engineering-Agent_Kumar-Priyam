"""Ownership endpoints: validation, reopen, tickets, follow-ups, GitHub webhook, feedback, requester memory,
notifications."""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..agent import followups, learning, lifecycle
from ..agent.dispatch import dispatch
from ..config import get_settings
from ..core import audit, events
from ..core.security import CurrentUser, require
from ..db import get_db
from ..models import Case, Feedback, FixAttempt, Followup, Notification, Ticket, User
from ..schemas import (
    FeedbackIn,
    FeedbackOut,
    FixMarkIn,
    FollowupOut,
    ReopenIn,
    TicketOut,
    TicketUpdateIn,
    ValidateIn,
)
from .cases import can_view, load_case
from .product import _Users, ticket_out

router = APIRouter(prefix="/api", tags=["ownership"])
DB = Annotated[Session, Depends(get_db)]
Pending = list[tuple[str, dict[str, Any]]]


def _collector() -> tuple[Pending, Any]:
    pending: Pending = []
    return pending, lambda ev, data: pending.append((ev, data))


def _publish(case_id: int, pending: Pending) -> None:
    for ev, data in pending:
        events.publish(events.channel_for_case(case_id), ev, data)


# --------------------------------------------------------------------------- validation
@router.post("/cases/{case_id}/validate")
def validate_case(case_id: int, body: ValidateIn, db: DB,
                  user: Annotated[User, Depends(require("case.validate"))]) -> dict:
    """The requester's verdict: solved closes the case; not solved reopens it with the reason as a fact."""
    case = load_case(db, user, case_id)
    pending, emit = _collector()
    try:
        stage = lifecycle.validate(db, case, user, solved=body.solved, comment=body.comment, emit=emit)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    _publish(case.id, pending)
    if not body.solved:
        dispatch(case.id, "reopened")
    return {"stage": stage, "case_id": case.id}


@router.post("/cases/{case_id}/reopen")
def reopen(case_id: int, body: ReopenIn, db: DB, user: Annotated[User, Depends(require("case.reopen"))]) -> dict:
    case = load_case(db, user, case_id)
    pending, emit = _collector()
    try:
        stage = lifecycle.reopen_case(db, case, reason=body.reason, actor=user, source_ref=f"user:{user.id}",
                                      emit=emit)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    _publish(case.id, pending)
    dispatch(case.id, "reopened")
    return {"stage": stage}


# --------------------------------------------------------------------------- tickets
@router.get("/tickets", response_model=list[TicketOut])
def list_tickets(db: DB, user: CurrentUser, case_id: int | None = None) -> list[TicketOut]:
    q = select(Ticket).order_by(Ticket.id)
    if case_id:
        q = q.where(Ticket.case_id == case_id)
    users = _Users(db)
    seen: dict[int, bool] = {}
    out = []
    for t in db.execute(q).scalars():
        if t.case_id not in seen:
            seen[t.case_id] = can_view(db, user, db.get(Case, t.case_id))
        if seen[t.case_id]:
            out.append(ticket_out(db, t, users))
    return out


@router.patch("/tickets/{ticket_id}", response_model=TicketOut)
def patch_ticket(ticket_id: int, body: TicketUpdateIn, db: DB,
                 user: Annotated[User, Depends(require("ticket.update"))]) -> TicketOut:
    t = db.get(Ticket, ticket_id)
    if not t:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    load_case(db, user, t.case_id)
    if body.assignee_id and not db.get(User, body.assignee_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown assignee")
    pending, emit = _collector()
    try:
        lifecycle.update_ticket(db, t, status=body.status, blocked_reason=body.blocked_reason,
                                assignee_id=body.assignee_id, external_ref=body.external_ref, actor_name=user.name,
                                actor_id=user.id, emit=emit)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    _publish(t.case_id, pending)
    return ticket_out(db, t)


# --------------------------------------------------------------------------- follow-ups
def _followup_out(db: Session, f: Followup, users: _Users) -> FollowupOut:
    out = FollowupOut.model_validate(f)
    case = db.get(Case, f.case_id)
    out.case_key, out.case_title = case.key, case.title
    if f.target_user_id:
        ref = users.ref(f.target_user_id)
        out.target_name = ref.name if ref else ""
    elif f.target_role:
        names = [u.name for u in db.execute(select(User).where(User.role == f.target_role)).scalars()]
        out.target_name = ", ".join(names) or f.target_role
    return out


@router.get("/cases/{case_id}/followups", response_model=list[FollowupOut])
def case_followups(case_id: int, db: DB, user: CurrentUser) -> list[FollowupOut]:
    load_case(db, user, case_id)
    users = _Users(db)
    rows = db.execute(select(Followup).where(Followup.case_id == case_id).order_by(Followup.id)).scalars()
    return [_followup_out(db, f, users) for f in rows]


@router.get("/followups", response_model=list[FollowupOut])
def all_followups(db: DB, user: Annotated[User, Depends(require("case.read_all"))],
                  state: str = "pending") -> list[FollowupOut]:
    q = select(Followup).order_by(Followup.due_at if state == "pending" else Followup.id.desc()).limit(200)
    if state != "all":
        q = q.where(Followup.status == state)
    users = _Users(db)
    return [_followup_out(db, f, users) for f in db.execute(q).scalars()]


@router.post("/followups/run")
def run_followups(user: Annotated[User, Depends(require("faults.manage"))], force: bool = True) -> dict:
    """Ops / demo button: reconcile and fire every pending follow-up now instead of waiting for its due time."""
    stats = followups.tick(force=force)
    return {"ok": True, **stats}


@router.post("/followups/{followup_id}/cancel", response_model=FollowupOut)
def cancel_followup(followup_id: int, db: DB, user: Annotated[User, Depends(require("case.read_all"))]
                    ) -> FollowupOut:
    f = db.get(Followup, followup_id)
    if not f:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Follow-up not found")
    if f.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"This follow-up is already {f.status}")
    f.status, f.result = "cancelled", f"cancelled by {user.name}"
    audit.record(db, action="followup.cancelled", actor_type="user", actor_id=user.id, case_id=f.case_id,
                 payload={"followup": f.id, "kind": f.kind})
    db.commit()
    events.publish(events.channel_for_case(f.case_id), "followups.updated", {"followup_id": f.id})
    return _followup_out(db, f, _Users(db))


# --------------------------------------------------------------------------- pull requests
def _apply_pr(db: Session, **kw: Any) -> dict:
    per_case: dict[int, Pending] = {}
    out = lifecycle.pr_event(db, emit_for=per_case, **kw)
    db.commit()
    for cid, pending in per_case.items():
        _publish(cid, pending)
    return out


@router.post("/webhooks/github")
async def github_webhook(request: Request, db: DB, x_github_event: str = Header(default=""),
                         x_hub_signature_256: str = Header(default="")) -> dict:
    """GitHub ``pull_request`` events: merged -> case moves to validating; tickets follow ENG-123 references."""
    raw = await request.body()
    s = get_settings()
    if s.github_webhook_secret:
        want = "sha256=" + hmac.new(s.github_webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(want, x_hub_signature_256 or ""):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad signature")
    elif s.app_env != "dev":
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GITHUB_WEBHOOK_SECRET is not configured")
    if x_github_event == "ping":
        return {"ok": True, "pong": True}
    if x_github_event != "pull_request":
        return {"ok": True, "ignored": x_github_event or "unknown event"}
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body is not JSON") from exc
    pr = payload.get("pull_request") or {}
    out = _apply_pr(db, action=str(payload.get("action", "")), merged=bool(pr.get("merged")),
                    branch=str((pr.get("head") or {}).get("ref", "")), url=str(pr.get("html_url", "")),
                    title=str(pr.get("title", "")),
                    actor_name=str(((pr.get("merged_by") or pr.get("user") or {}).get("login")) or "GitHub"))
    return {"ok": True, **out}


@router.post("/fix-attempts/{attempt_id}/mark")
def mark_fix(attempt_id: int, body: FixMarkIn, db: DB, user: Annotated[User, Depends(require("fix.review"))]) -> dict:
    """For patches saved locally (no GitHub token): an engineer records that the change was merged or dropped.
    Runs the same path as the webhook."""
    f = db.get(FixAttempt, attempt_id)
    if not f:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fix attempt not found")
    load_case(db, user, f.case_id)
    if f.status not in ("pr_open", "pr_local"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"This attempt is {f.status}; only an open PR can be marked")
    return _apply_pr(db, action="closed", merged=body.action == "merged", branch=f.branch, url=f.pr_url,
                     actor_name=user.name)


# --------------------------------------------------------------------------- feedback + memory
@router.post("/cases/{case_id}/feedback", response_model=FeedbackOut, status_code=201)
def give_feedback(case_id: int, body: FeedbackIn, db: DB,
                  user: Annotated[User, Depends(require("feedback.create"))]) -> Feedback:
    case = load_case(db, user, case_id)
    try:
        fb, lesson = learning.record_feedback(db, user, case, target_type=body.target_type, target_id=body.target_id,
                                              verdict=body.verdict, correction=body.correction)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()
    events.publish(events.channel_for_case(case.id), "feedback", {"target_id": body.target_id,
                                                                  "lesson_id": lesson.id if lesson else None})
    return fb


@router.get("/cases/{case_id}/feedback", response_model=list[FeedbackOut])
def my_feedback(case_id: int, db: DB, user: CurrentUser) -> list[Feedback]:
    load_case(db, user, case_id)
    return list(db.execute(select(Feedback).where(Feedback.case_id == case_id, Feedback.user_id == user.id)
                           .order_by(Feedback.id)).scalars())


@router.get("/me/memory")
def my_memory(user: CurrentUser) -> list[dict]:
    return [{"key": k, **(v if isinstance(v, dict) else {"value": str(v)})} for k, v in (user.profile or {}).items()]


@router.delete("/me/memory/{key}")
def forget(key: str, db: DB, user: CurrentUser) -> dict:
    me = db.get(User, user.id)
    if not learning.forget(db, me, key):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing remembered under that key")
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- notifications
@router.get("/notifications/summary")
def notification_summary(db: DB, user: CurrentUser) -> dict:
    unread = db.execute(select(Notification.id).where(Notification.user_id == user.id,
                                                      Notification.read.is_(False))).all()
    return {"unread": len(unread)}


@router.post("/notifications/read-all")
def read_all(db: DB, user: CurrentUser) -> dict:
    n = db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read.is_(False))
                   .values(read=True)).rowcount
    db.commit()
    return {"ok": True, "marked": n}

