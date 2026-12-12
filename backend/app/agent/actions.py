"""Case actions shared by agent tools and API endpoints.

Keeping these in one place means a human override and an agent decision write the
same rows, the same audit entries and the same live events.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Case, CaseFact, Classification, Message, Notification, User
from ..schemas import ClassificationOut, MessageOut

Emit = Callable[[str, dict[str, Any]], None]

# Where a case goes after it is classified. The model may suggest another stage, but
# only from this set of reachable stages.
NEXT_STAGE: dict[str, str] = {
    "bug": "investigating",
    "config": "investigating",
    "feature": "product",
    "enhancement": "product",
    "duplicate": "validating",
}
# Stages that classification may move a case out of (later stages keep their stage).
RECLASSIFIABLE_STAGES = {"intake", "classifying", "investigating", "product"}

LABELS = ["bug", "feature", "enhancement", "config", "duplicate"]


def next_case_key(db: Session) -> str:
    """CR-1001, CR-1002... Based on the highest key, so seeded cases (CR-1004) never collide."""
    nums = [int(k.split("-")[1]) for k in db.execute(select(Case.key).where(Case.key.like("CR-%"))).scalars()
            if k.split("-")[1].isdigit()]
    return f"CR-{max(nums, default=1000) + 1}"


def message_payload(msg: Message) -> dict[str, Any]:
    return MessageOut.model_validate(msg).model_dump(mode="json")


def case_payload(case: Case) -> dict[str, Any]:
    return {"id": case.id, "stage": case.stage, "type": case.type, "title": case.title,
            "summary": case.summary, "agent_busy": case.agent_busy, "cost_usd": case.cost_usd}


def post_message(db: Session, case: Case, content: str, *, author_type: str = "agent",
                 meta: dict[str, Any] | None = None, emit: Emit | None = None,
                 author_id: int | None = None) -> Message:
    msg = Message(case_id=case.id, author_type=author_type, author_id=author_id, content=content, meta=meta or {})
    db.add(msg)
    db.flush()
    db.refresh(msg)
    if emit:
        emit("message.created", message_payload(msg))
    return msg


def record_fact(db: Session, case: Case, *, key: str, value: str, confidence: float, source_type: str,
                source_ref: str = "") -> tuple[CaseFact, CaseFact | None]:
    """Append a fact; an active fact with the same key is superseded, never edited."""
    prev = db.execute(
        select(CaseFact).where(CaseFact.case_id == case.id, CaseFact.key == key, CaseFact.status == "active")
    ).scalar_one_or_none()
    fact = CaseFact(case_id=case.id, key=key, value=value, confidence=confidence,
                    source_type=source_type, source_ref=source_ref)
    db.add(fact)
    db.flush()
    if prev:
        prev.status = "superseded"
        prev.superseded_by = fact.id
    return fact, prev


def current_classification(db: Session, case_id: int) -> Classification | None:
    return db.execute(
        select(Classification).where(Classification.case_id == case_id, Classification.superseded_by.is_(None))
        .order_by(Classification.version.desc()).limit(1)
    ).scalar_one_or_none()


def classify(db: Session, case: Case, *, label: str, confidence: float, rationale: str, trigger: str,
             decided_by: str, alt_label: str = "", evidence_ids: list[int] | None = None,
             next_stage: str | None = None, actor_name: str = "", sufficiency: str = "",
             emit: Emit | None = None, actor_id: int | str = "") -> tuple[Classification, Classification | None]:
    """Write a new classification version; the previous one points at it via ``superseded_by``."""
    prev = current_classification(db, case.id)
    row = Classification(
        case_id=case.id, version=(prev.version + 1) if prev else 1, label=label, confidence=confidence,
        rationale=rationale, alt_label=alt_label, evidence_ids=evidence_ids or [], trigger=trigger,
        decided_by=decided_by,
    )
    db.add(row)
    db.flush()
    if prev:
        prev.superseded_by = row.id

    old_stage = case.stage
    case.type = label
    if case.stage in RECLASSIFIABLE_STAGES:
        case.stage = next_stage or NEXT_STAGE.get(label, case.stage)

    if prev and prev.label == label:
        head = f"Classification **{label}** confirmed (v{row.version})"
    elif prev:
        head = f"Reclassified from **{prev.label}** to **{label}**"
    else:
        head = f"Classified as **{label}**"
    meta = {
        "kind": "classification",
        "classification_id": row.id,
        "version": row.version,
        "label": label,
        "previous_label": prev.label if prev else None,
        "confidence": confidence,
        "rationale": rationale,
        "sufficiency": sufficiency,
        "trigger": trigger,
        "decided_by": decided_by,
        "actor_name": actor_name,
        "stage_from": old_stage,
        "stage_to": case.stage,
    }
    post_message(db, case, head, author_type="system", meta=meta, emit=emit)
    audit.record(db, action="classification.set", actor_type="user" if decided_by == "human" else "agent",
                 actor_id=actor_id, case_id=case.id,
                 payload={"version": row.version, "label": label, "previous": prev.label if prev else None,
                          "trigger": trigger, "confidence": confidence})
    if emit:
        emit("classification", ClassificationOut.model_validate(row).model_dump(mode="json"))
        emit("case.updated", case_payload(case))
    return row, prev


def notify_role(db: Session, case: Case, role: str, *, kind: str, title: str, body: str = "") -> int:
    users = db.execute(select(User).where(User.role == role)).scalars().all()
    for u in users:
        db.add(Notification(user_id=u.id, case_id=case.id, kind=kind, title=title, body=body))
    db.flush()
    return len(users)


def notify_user(db: Session, case: Case, user_id: int, *, kind: str, title: str, body: str = "") -> None:
    db.add(Notification(user_id=user_id, case_id=case.id, kind=kind, title=title, body=body))
    db.flush()


def escalate(db: Session, case: Case, *, reason: str, to_role: str, message: str, source: str = "agent",
             emit: Emit | None = None) -> Message:
    """Hand the case to a human: stage escalated, notify the role, tell the requester."""
    case.stage = "escalated"
    n = notify_role(db, case, to_role, kind="escalation", title=f"{case.key} escalated: {reason[:120]}",
                    body=message)
    msg = post_message(db, case, message, meta={"kind": "escalation", "reason": reason, "to_role": to_role,
                                                "source": source, "notified": n}, emit=emit)
    audit.record(db, action="case.escalated", actor_type="agent", case_id=case.id,
                 payload={"reason": reason, "to_role": to_role, "source": source})
    if emit:
        emit("case.updated", case_payload(case))
    return msg
