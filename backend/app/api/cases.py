from __future__ import annotations

import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..agent import actions, learning
from ..agent.dispatch import dispatch
from ..agent.policy import get_policy
from ..core import audit, events
from ..core.rbac import has_permission
from ..core.security import CurrentUser, require
from ..db import get_db
from ..models import (
    AgentStep,
    AuditLog,
    Case,
    CaseFact,
    CaseParticipant,
    Classification,
    Evidence,
    Feedback,
    FixAttempt,
    Hypothesis,
    Message,
    User,
)
from ..schemas import (
    AuditOut,
    CaseCreateIn,
    CaseDetailOut,
    CaseSummaryOut,
    ClassificationOut,
    ClassificationOverrideIn,
    EvidenceOut,
    FactOut,
    FixAttemptOut,
    HypothesisOut,
    InvestigationOut,
    MessageIn,
    MessageOut,
    StepOut,
)

router = APIRouter(prefix="/api/cases", tags=["cases"])
DB = Annotated[Session, Depends(get_db)]


def _next_key(db: Session) -> str:
    return actions.next_case_key(db)


def can_view(db: Session, user: User, case: Case) -> bool:
    if has_permission(user.role, "case.read_all") or case.requester_id == user.id:
        return True
    return db.execute(
        select(CaseParticipant).where(CaseParticipant.case_id == case.id, CaseParticipant.user_id == user.id)
    ).scalar_one_or_none() is not None


def load_case(db: Session, user: User, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
    if not can_view(db, user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not a participant on this case")
    return case


def _title_from(message: str) -> str:
    first = message.strip().splitlines()[0]
    return (first[:117] + "...") if len(first) > 120 else first


@router.post("", response_model=CaseDetailOut, status_code=201)
def create_case(body: CaseCreateIn, db: DB, user: Annotated[User, Depends(require("case.create"))]) -> CaseDetailOut:
    case = Case(key=_next_key(db), title=body.title or _title_from(body.message), requester_id=user.id)
    db.add(case)
    db.flush()
    db.add(Message(case_id=case.id, author_type="user", author_id=user.id, content=body.message))
    audit.record(db, action="case.created", actor_type="user", actor_id=user.id, case_id=case.id,
                 payload={"key": case.key, "title": case.title})
    db.commit()
    dispatch(case.id, "message")
    return get_case(case.id, db, user)


@router.get("", response_model=list[CaseSummaryOut])
def list_cases(db: DB, user: CurrentUser, scope: str = "mine") -> list[Case]:
    q = select(Case).options(selectinload(Case.requester)).order_by(Case.updated_at.desc())
    if scope != "all" or not has_permission(user.role, "case.read_all"):
        part = select(CaseParticipant.case_id).where(CaseParticipant.user_id == user.id)
        q = q.where((Case.requester_id == user.id) | (Case.id.in_(part)))
    return list(db.execute(q).scalars())


@router.get("/{case_id}", response_model=CaseDetailOut)
def get_case(case_id: int, db: DB, user: CurrentUser) -> CaseDetailOut:
    case = load_case(db, user, case_id)
    msgs = db.execute(select(Message).options(selectinload(Message.author))
                      .where(Message.case_id == case.id).order_by(Message.id)).scalars()
    cls = db.execute(select(Classification).where(Classification.case_id == case.id)
                     .order_by(Classification.version)).scalars()
    facts = db.execute(select(CaseFact).where(CaseFact.case_id == case.id).order_by(CaseFact.id)).scalars()
    out = CaseDetailOut.model_validate(case)
    out.messages = [MessageOut.model_validate(m) for m in msgs]
    out.classifications = [ClassificationOut.model_validate(c) for c in cls]
    out.facts = [FactOut.model_validate(f) for f in facts]
    if user.id == case.requester_id or has_permission(user.role, "case.read_all"):
        out.requester_memory = [{"key": k, **(v if isinstance(v, dict) else {"value": str(v)})}
                                for k, v in (case.requester.profile or {}).items()]
    return out


@router.post("/{case_id}/messages", response_model=MessageOut, status_code=201)
def post_message(case_id: int, body: MessageIn, db: DB,
                 user: Annotated[User, Depends(require("case.message"))]) -> Message:
    case = load_case(db, user, case_id)
    msg = Message(case_id=case.id, author_type="user", author_id=user.id, content=body.content)
    db.add(msg)
    audit.record(db, action="message.user", actor_type="user", actor_id=user.id, case_id=case.id,
                 payload={"chars": len(body.content)})
    db.commit()
    db.refresh(msg)
    events.publish(events.channel_for_case(case.id), "message.created",
                   MessageOut.model_validate(msg).model_dump(mode="json"))
    dispatch(case.id, "message", message_id=msg.id)
    return msg


@router.post("/{case_id}/classification/override", response_model=ClassificationOut, status_code=201)
def override_classification(case_id: int, body: ClassificationOverrideIn, db: DB,
                            user: Annotated[User, Depends(require("classification.override"))]) -> Classification:
    """A PM or engineer corrects the agent. Stored as a human decision plus a feedback row; the agent re-plans."""
    case = load_case(db, user, case_id)
    if case.stage in ("closed", "resolved"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Reopen the case before changing its classification")
    prev = actions.current_classification(db, case.id)
    if prev and prev.label == body.label:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The case is already classified as {body.label}")
    pending: list[tuple[str, dict]] = []
    row, prev = actions.classify(
        db, case, label=body.label, confidence=1.0, rationale=body.reason, trigger="human_override",
        decided_by="human", actor_name=user.name, actor_id=user.id,
        emit=lambda ev, data: pending.append((ev, data)),
    )
    fb = Feedback(case_id=case.id, target_type="classification", target_id=prev.id if prev else row.id,
                  user_id=user.id, verdict="correction",
                  correction=f"{prev.label if prev else 'unclassified'} -> {body.label}: {body.reason}")
    db.add(fb)
    db.flush()
    if prev:  # a human correction of the agent's call is a lesson for similar future requests
        learning.lesson_from_override(db, case, user, old=prev.label, new=body.label, reason=body.reason,
                                      feedback_id=fb.id)
    db.commit()
    db.refresh(row)
    for ev, data in pending:
        events.publish(events.channel_for_case(case.id), ev, data)
    dispatch(case.id, "override", classification_id=row.id)
    return row


@router.get("/{case_id}/steps", response_model=list[StepOut])
def list_steps(case_id: int, db: DB, user: CurrentUser) -> list[AgentStep]:
    load_case(db, user, case_id)
    return list(db.execute(select(AgentStep).where(AgentStep.case_id == case_id).order_by(AgentStep.id)).scalars())


@router.get("/{case_id}/investigation", response_model=InvestigationOut)
def investigation(case_id: int, db: DB, user: CurrentUser) -> InvestigationOut:
    """Evidence, hypotheses and fix attempts for the investigation workspace."""
    load_case(db, user, case_id)

    def all_of(model, order):
        return list(db.execute(select(model).where(model.case_id == case_id).order_by(*order)).scalars())

    return InvestigationOut(
        hypotheses=[HypothesisOut.model_validate(h) for h in all_of(Hypothesis, (Hypothesis.rank, Hypothesis.id))],
        evidence=[EvidenceOut.model_validate(e) for e in all_of(Evidence, (Evidence.id,))],
        fix_attempts=[FixAttemptOut.model_validate(f) for f in all_of(FixAttempt, (FixAttempt.attempt_no,))],
        max_fix_attempts=int(get_policy().budgets.get("max_fix_attempts", 3)),
    )


@router.get("/{case_id}/timeline", response_model=list[AuditOut])
def timeline(case_id: int, db: DB, user: CurrentUser) -> list[AuditLog]:
    load_case(db, user, case_id)
    return list(db.execute(select(AuditLog).where(AuditLog.case_id == case_id).order_by(AuditLog.id)).scalars())


@router.get("/{case_id}/stream")
async def stream(case_id: int, request: Request, db: DB, user: CurrentUser) -> StreamingResponse:
    """Server-Sent Events: agent steps, messages and stage changes for one case."""
    load_case(db, user, case_id)
    channel = events.channel_for_case(case_id)
    queue = events.subscribe(channel)

    async def gen():
        try:
            yield "event: ready\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"event: {item['event']}\ndata: {json.dumps(item['data'])}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            events.unsubscribe(channel, queue)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
