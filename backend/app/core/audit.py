"""Hash-chained, append-only audit trail.

Every row stores ``hash = sha256(prev_hash + canonical(row))``. Editing or deleting
any historical row breaks the chain, which ``verify_chain`` detects. This is cheap
tamper evidence without a ledger database.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditLog, utcnow

GENESIS = "0" * 64


def _ts(dt) -> str:
    """Normalise to naive-UTC ISO so SQLite (drops tz) and Postgres (keeps tz) hash identically."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    return dt.isoformat()


def _digest(prev_hash: str, case_id: int | None, actor_type: str, actor_id: str, action: str,
            payload: dict[str, Any], ts: str) -> str:
    canonical = json.dumps(
        {"prev": prev_hash, "case": case_id, "actor_type": actor_type, "actor_id": actor_id,
         "action": action, "payload": payload, "ts": ts},
        sort_keys=True, default=str, separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def record(db: Session, *, action: str, actor_type: str = "system", actor_id: str | int = "",
           case_id: int | None = None, payload: dict[str, Any] | None = None) -> AuditLog:
    """Append an audit entry. Caller commits (so the entry is atomic with the change it records)."""
    payload = json.loads(json.dumps(payload or {}, default=str))
    last = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).scalar_one_or_none()
    prev_hash = last.hash if last else GENESIS
    ts = utcnow()
    entry = AuditLog(
        case_id=case_id, actor_type=actor_type, actor_id=str(actor_id), action=action,
        payload=payload, prev_hash=prev_hash, created_at=ts,
        hash=_digest(prev_hash, case_id, actor_type, str(actor_id), action, payload, _ts(ts)),
    )
    db.add(entry)
    db.flush()
    return entry


def verify_chain(db: Session) -> dict[str, Any]:
    prev = GENESIS
    count = 0
    for row in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars():
        expected = _digest(prev, row.case_id, row.actor_type, row.actor_id, row.action, row.payload,
                           _ts(row.created_at))
        if row.prev_hash != prev or row.hash != expected:
            return {"ok": False, "broken_at": row.id, "checked": count}
        prev = row.hash
        count += 1
    return {"ok": True, "checked": count}
