"""Health, platform info, notifications, knowledge browsing, audit and fault injection."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agent.policy import get_policy
from ..config import get_settings
from ..core import audit, faults
from ..core.security import CurrentUser, require
from ..db import get_db
from ..models import FaultFlag, KnowledgeItem, Notification, User
from ..schemas import FaultIn, KnowledgeOut, NotificationOut

router = APIRouter(prefix="/api", tags=["system"])
DB = Annotated[Session, Depends(get_db)]


@router.get("/health")
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "app": s.app_name, "env": s.app_env, "llm_provider": s.llm_provider,
            "llm_configured": s.llm_enabled}


def _chains() -> dict:
    """Each tier's model chain and the models currently skipped (quota used up / unavailable)."""
    from ..llm.router import get_router

    try:
        r = get_router()
    except Exception:  # no key: routing is not set up
        return {}
    return {"agent": r.chain_for("agent"), "strong": r.chain_for("strong"), "cheap": r.chain_for("cheap"),
            "skipped": r.available()}


@router.get("/platform")
def platform(user: CurrentUser) -> dict:
    s = get_settings()
    return {
        "models": {"agent": s.llm_model_agent, "strong": s.llm_model_strong, "cheap": s.llm_model_cheap},
        "fallback_chains": _chains(),
        "llm_configured": s.llm_enabled,
        "github_configured": bool(s.github_token),
        "budgets": get_policy().budgets,
    }


@router.get("/notifications", response_model=list[NotificationOut])
def notifications(db: DB, user: CurrentUser, unread_only: bool = False) -> list[Notification]:
    q = select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()).limit(100)
    if unread_only:
        q = q.where(Notification.read.is_(False))
    return list(db.execute(q).scalars())


@router.post("/notifications/{nid}/read")
def mark_read(nid: int, db: DB, user: CurrentUser) -> dict:
    n = db.get(Notification, nid)
    if not n or n.user_id != user.id:
        raise HTTPException(404, "Notification not found")
    n.read = True
    db.commit()
    return {"ok": True}


@router.get("/knowledge", response_model=list[KnowledgeOut])
def knowledge(db: DB, user: Annotated[User, Depends(require("knowledge.read"))], kind: str | None = None) -> list:
    q = select(KnowledgeItem).order_by(KnowledgeItem.authority.desc(), KnowledgeItem.id)
    if kind:
        q = q.where(KnowledgeItem.kind == kind)
    return list(db.execute(q).scalars())


@router.get("/audit/verify")
def audit_verify(db: DB, user: Annotated[User, Depends(require("audit.read"))]) -> dict:
    return audit.verify_chain(db)


@router.get("/faults")
def list_faults(db: DB, user: Annotated[User, Depends(require("faults.manage"))]) -> list[dict]:
    state = {f.name: f for f in db.execute(select(FaultFlag)).scalars()}
    return [{**k, "enabled": bool(state.get(k["name"]) and state[k["name"]].enabled)} for k in faults.KNOWN_FLAGS]


@router.post("/faults")
def set_fault(body: FaultIn, db: DB, user: Annotated[User, Depends(require("faults.manage"))]) -> dict:
    faults.set_flag(db, body.name, body.enabled, body.params)
    audit.record(db, action="fault.set", actor_type="user", actor_id=user.id,
                 payload={"name": body.name, "enabled": body.enabled})
    db.commit()
    return {"ok": True}
