"""Product endpoints: PRD versions and diffs, decisions, conflict resolution, approvals inbox."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agent import product
from ..agent.dispatch import dispatch
from ..core import events
from ..core.rbac import has_permission
from ..core.security import CurrentUser, require
from ..db import get_db
from ..models import PRD, Approval, Case, CaseParticipant, Conflict, Decision, Ticket, User
from ..schemas import (
    ApprovalDecideIn,
    ApprovalOut,
    ConflictOut,
    ConflictResolveIn,
    DecisionOut,
    PrdDiffOut,
    PrdOut,
    ProductOut,
    TicketOut,
    UserRef,
)
from .cases import can_view, load_case

router = APIRouter(prefix="/api", tags=["product"])
DB = Annotated[Session, Depends(get_db)]


# --------------------------------------------------------------------------- serialisers
class _Users:
    """Small per-request cache so lists don't query the same user repeatedly."""

    def __init__(self, db: Session):
        self.db, self.cache = db, {}

    def ref(self, uid: int | None) -> UserRef | None:
        if not uid:
            return None
        if uid not in self.cache:
            u = self.db.get(User, uid)
            self.cache[uid] = UserRef(id=u.id, name=u.name, role=u.role, team=u.team,
                                      avatar_color=u.avatar_color) if u else None
        return self.cache[uid]


def decision_out(d: Decision, users: _Users) -> DecisionOut:
    return DecisionOut(id=d.id, topic=d.topic, statement=d.statement, status=d.status,
                       source_user=users.ref(d.source_user_id), source_message_id=d.source_message_id,
                       approved_by=users.ref(d.approved_by), supersedes_id=d.supersedes_id, rationale=d.rationale,
                       created_at=d.created_at)


def prd_out(p: PRD, users: _Users) -> PrdOut:
    return PrdOut(id=p.id, version=p.version, title=p.title, body=p.body or {}, status=p.status,
                  approved_by=users.ref(p.approved_by), approved_at=p.approved_at, created_at=p.created_at)


def conflict_out(db: Session, c: Conflict, users: _Users, case: Case | None = None) -> ConflictOut:
    case = case or db.get(Case, c.case_id)
    win = db.get(Decision, c.winning_decision_id) if c.winning_decision_id else None
    return ConflictOut(
        id=c.id, case_id=c.case_id, topic=c.topic, summary=c.summary, suggestion=c.suggestion, status=c.status,
        outcome=c.outcome, resolution=c.resolution, existing=decision_out(db.get(Decision, c.decision_a_id), users),
        incoming=decision_out(db.get(Decision, c.decision_b_id), users),
        winning=decision_out(win, users) if win else None, resolved_by=users.ref(c.resolved_by),
        resolved_at=c.resolved_at, created_at=c.created_at, case_key=case.key, case_title=case.title)


def approval_out(db: Session, a: Approval, users: _Users, viewer: User, *, with_prd: bool = False) -> ApprovalOut:
    case = db.get(Case, a.case_id)
    prd_id = (a.details or {}).get("prd_id")
    prd = db.get(PRD, prd_id) if with_prd and a.kind == "prd" and prd_id else None
    return ApprovalOut(
        id=a.id, case_id=a.case_id, kind=a.kind, title=a.title, details=a.details or {},
        requested_from_role=a.requested_from_role, status=a.status, decided_by=users.ref(a.decided_by),
        reason=a.reason, created_at=a.created_at, decided_at=a.decided_at, case_key=case.key, case_title=case.title,
        requester=users.ref(case.requester_id),
        can_decide=a.status == "pending" and has_permission(viewer.role, "approval.decide")
        and product.can_decide(viewer, a),
        prd=prd_out(prd, users) if prd else None)


def ticket_out(db: Session, t: Ticket, users: _Users | None = None) -> TicketOut:
    deps = [d for d in (db.get(Ticket, i) for i in t.depends_on or []) if d]
    prd = db.get(PRD, t.prd_id) if t.prd_id else None
    case = db.get(Case, t.case_id)
    users = users or _Users(db)
    return TicketOut(id=t.id, key=t.key, title=t.title, description=t.description,
                     acceptance_criteria=t.acceptance_criteria, status=t.status, depends_on=[d.key for d in deps],
                     waiting_on=[{"key": d.key, "status": d.status} for d in deps if d.status != "done"],
                     blocked_reason=t.blocked_reason or "", external_ref=t.external_ref or "",
                     assignee=users.ref(t.assignee_id), prd_version=prd.version if prd else None,
                     case_id=case.id, case_key=case.key, case_title=case.title, case_stage=case.stage,
                     created_at=t.created_at, updated_at=t.updated_at)


def _publish(case_id: int, pending: list[tuple[str, dict]]) -> None:
    for ev, data in pending:
        events.publish(events.channel_for_case(case_id), ev, data)


# --------------------------------------------------------------------------- case product view
@router.get("/cases/{case_id}/product", response_model=ProductOut)
def case_product(case_id: int, db: DB, user: CurrentUser) -> ProductOut:
    case = load_case(db, user, case_id)
    users = _Users(db)
    conflicts = db.execute(select(Conflict).where(Conflict.case_id == case.id).order_by(Conflict.id)).scalars()
    approvals = db.execute(select(Approval).where(Approval.case_id == case.id).order_by(Approval.id)).scalars()
    return ProductOut(
        prds=[prd_out(p, users) for p in product.prds(db, case.id)],
        decisions=[decision_out(d, users) for d in product.decisions(db, case.id)],
        conflicts=[conflict_out(db, c, users, case) for c in conflicts],
        approvals=[approval_out(db, a, users, user) for a in approvals],
        tickets=[ticket_out(db, t) for t in product.tickets(db, case.id)],
    )


@router.get("/cases/{case_id}/prd/diff", response_model=PrdDiffOut)
def prd_diff(case_id: int, db: DB, user: CurrentUser, from_version: int, to_version: int) -> PrdDiffOut:
    case = load_case(db, user, case_id)
    by_v = {p.version: p for p in product.prds(db, case.id)}
    if from_version not in by_v or to_version not in by_v:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "PRD version not found")
    return PrdDiffOut(from_version=from_version, to_version=to_version,
                      sections=product.diff_versions(by_v[from_version], by_v[to_version]))


# --------------------------------------------------------------------------- conflicts
@router.get("/conflicts", response_model=list[ConflictOut])
def list_conflicts(db: DB, user: CurrentUser, state: str = "open") -> list[ConflictOut]:
    q = select(Conflict).order_by(Conflict.id.desc())
    if state != "all":
        q = q.where(Conflict.status == state)
    users = _Users(db)
    out = []
    for c in db.execute(q).scalars():
        case = db.get(Case, c.case_id)
        if can_view(db, user, case):
            out.append(conflict_out(db, c, users, case))
    return out


@router.post("/conflicts/{conflict_id}/resolve", response_model=ConflictOut)
def resolve_conflict(conflict_id: int, body: ConflictResolveIn, db: DB,
                     user: Annotated[User, Depends(require("conflict.resolve"))]) -> ConflictOut:
    c = db.get(Conflict, conflict_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conflict not found")
    load_case(db, user, c.case_id)
    pending: list[tuple[str, dict]] = []
    try:
        product.resolve_conflict(db, c, user, outcome=body.outcome, rationale=body.rationale,
                                 statement=body.statement, emit=lambda ev, data: pending.append((ev, data)))
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    _publish(c.case_id, pending)
    dispatch(c.case_id, "conflict_resolved", conflict_id=c.id)
    return conflict_out(db, c, _Users(db))


# --------------------------------------------------------------------------- approvals
@router.get("/approvals", response_model=list[ApprovalOut])
def list_approvals(db: DB, user: CurrentUser, state: str = "pending") -> list[ApprovalOut]:
    """Approvals the viewer can see: waiting on their role, or on cases they take part in."""
    q = select(Approval).order_by(Approval.id.desc())
    if state != "all":
        q = q.where(Approval.status == state)
    users = _Users(db)
    out = []
    for a in db.execute(q).scalars():
        case = db.get(Case, a.case_id)
        if product.can_decide(user, a) or can_view(db, user, case):
            out.append(approval_out(db, a, users, user, with_prd=True))
    return out


@router.post("/approvals/{approval_id}/decide", response_model=ApprovalOut)
def decide_approval(approval_id: int, body: ApprovalDecideIn, db: DB,
                    user: Annotated[User, Depends(require("approval.decide"))]) -> ApprovalOut:
    a = db.get(Approval, approval_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Approval not found")
    if body.decision == "reject" and len(body.reason.strip()) < 5:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Say what needs to change (a reason is required)")
    pending: list[tuple[str, dict]] = []
    try:
        product.decide_approval(db, a, user, approve=body.decision == "approve", reason=body.reason,
                                emit=lambda ev, data: pending.append((ev, data)))
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    # The decider becomes a participant, so the case shows up in their lists.
    if not db.execute(select(CaseParticipant).where(CaseParticipant.case_id == a.case_id,
                                                    CaseParticipant.user_id == user.id)).scalar_one_or_none():
        db.add(CaseParticipant(case_id=a.case_id, user_id=user.id, role_on_case="approver"))
    db.commit()
    _publish(a.case_id, pending)
    dispatch(a.case_id, "approval", approval_id=a.id)
    return approval_out(db, a, _Users(db), user, with_prd=True)


@router.get("/inbox/summary")
def inbox_summary(db: DB, user: CurrentUser) -> dict:
    """Counts for the sidebar: approvals waiting on the viewer's role, open conflicts they can resolve."""
    approvals = sum(1 for a in db.execute(select(Approval).where(Approval.status == "pending")).scalars()
                    if product.can_decide(user, a))
    conflicts = 0
    if has_permission(user.role, "conflict.resolve"):
        conflicts = len(list(db.execute(select(Conflict.id).where(Conflict.status == "open")).scalars()))
    return {"approvals": approvals, "conflicts": conflicts, "total": approvals + conflicts}
