"""Demo data: one user per role, and the organisation's knowledge base.

All demo accounts share the password ``demo1234`` (documented in the README).
Run ``python -m app.seed --reset`` to wipe and reseed.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .core import audit
from .core.security import hash_password
from .db import Base, engine, init_db, session_scope
from .models import KnowledgeItem, Role, User

DEMO_PASSWORD = "demo1234"

DEMO_USERS = [
    # email, name, role, team, title, colour
    ("priya@credresolve.dev", "Priya Sharma", Role.requester, "Collections Ops", "Ops Manager, Pune centre", "#f97316"),
    ("rahul@credresolve.dev", "Rahul Verma", Role.requester, "Finance", "Finance Controller", "#0ea5e9"),
    ("ananya@credresolve.dev", "Ananya Iyer", Role.pm, "Product", "Product Manager, Collections", "#8b5cf6"),
    ("vikram@credresolve.dev", "Vikram Rao", Role.engineer, "Platform Engineering", "Senior Engineer", "#10b981"),
    ("meera@credresolve.dev", "Meera Nair", Role.approver, "Collections", "Head of Collections", "#ec4899"),
    ("arjun@credresolve.dev", "Arjun Mehta", Role.compliance, "Compliance", "Compliance Officer", "#eab308"),
    ("admin@credresolve.dev", "Platform Admin", Role.admin, "Platform", "Administrator", "#64748b"),
]

SEED_DIR = Path(__file__).parent / "knowledge" / "seed"


def _parse_md(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        return yaml.safe_load(fm) or {}, body.strip()
    return {}, text.strip()


def _to_dt(v) -> datetime | None:
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(v)).replace(tzinfo=UTC)


def seed_users(db: Session) -> None:
    pw = hash_password(DEMO_PASSWORD)
    for email, name, role, team, title, colour in DEMO_USERS:
        if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
            continue
        db.add(User(email=email, name=name, role=role.value, team=team, title=title,
                    password_hash=pw, avatar_color=colour, profile={}))
    db.flush()


def seed_knowledge(db: Session) -> None:
    if db.execute(select(func.count(KnowledgeItem.id))).scalar():
        return
    for path in sorted(SEED_DIR.glob("*.md")):
        fm, body = _parse_md(path)
        db.add(KnowledgeItem(
            kind=fm.get("kind", "doc"), title=fm.get("title", path.stem), body=body,
            tags=fm.get("tags", []), source=fm.get("source", path.name),
            authority=int(fm.get("authority", 50)),
            effective_from=_to_dt(fm.get("effective_from")), effective_to=_to_dt(fm.get("effective_to")),
        ))
    db.flush()


def seed_all(db: Session) -> None:
    from .demo.product_seed import seed_product_case

    seed_users(db)
    seed_knowledge(db)
    audit.record(db, action="system.seed", actor_type="system", payload={"users": len(DEMO_USERS)})
    seed_product_case(db)


def seed_if_empty() -> None:
    init_db()
    with session_scope() as db:
        if not db.execute(select(func.count(User.id))).scalar():
            seed_all(db)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--reset", action="store_true", help="drop all tables first")
    args = p.parse_args()
    if args.reset:
        Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as db:
        seed_all(db)
    print("Seeded demo users (password: demo1234) and knowledge base.")


if __name__ == "__main__":
    main()
