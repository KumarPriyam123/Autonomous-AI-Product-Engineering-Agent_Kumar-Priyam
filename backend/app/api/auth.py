from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.rbac import permissions_for
from ..core.security import CurrentUser, create_token, verify_password
from ..db import get_db
from ..models import User
from ..schemas import LoginIn, TokenOut, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])
DB = Annotated[Session, Depends(get_db)]


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: DB) -> TokenOut:
    user = db.execute(select(User).where(User.email == body.email.lower().strip())).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    audit.record(db, action="auth.login", actor_type="user", actor_id=user.id)
    db.commit()
    return TokenOut(access_token=create_token(user), user=UserOut.model_validate(user),
                    permissions=permissions_for(user.role))


@router.get("/me", response_model=TokenOut)
def me(user: CurrentUser) -> TokenOut:
    return TokenOut(access_token="", user=UserOut.model_validate(user), permissions=permissions_for(user.role))


@router.get("/demo-users", response_model=list[UserOut])
def demo_users(db: DB) -> list[User]:
    """Public list of seeded demo personas so reviewers can switch roles in one click."""
    return list(db.execute(select(User).order_by(User.id)).scalars())
