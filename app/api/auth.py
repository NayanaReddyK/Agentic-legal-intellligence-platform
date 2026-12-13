"""Authentication, session refresh/revocation, and Admin user management routes."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, record_audit, require_roles
from app.auth.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.db.models import RefreshToken, User
from app.db.session import get_db

router = APIRouter(tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=200)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class CreateUserRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=200)
    role: str = Field(default="lawyer", pattern="^(admin|lawyer|clerk)$")


class UpdateUserStatusRequest(BaseModel):
    status: str = Field(pattern="^(active|suspended)$")


def _issue_tokens(db: Session, user: User) -> dict:
    access_token = create_access_token(user_id=user.id, role=user.role)
    raw_refresh, refresh_hash, expires_at = generate_refresh_token()
    db.add(RefreshToken(user_id=user.id, token_hash=refresh_hash, expires_at=expires_at))
    db.commit()
    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "status": user.status,
        },
    }


@router.post("/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        record_audit(
            db,
            user_id=user.id if user else None,
            action="auth.login_failed",
            resource_type="user",
            resource_id=payload.email,
            outcome="denied",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is suspended.",
        )
    tokens = _issue_tokens(db, user)
    record_audit(
        db,
        user_id=user.id,
        action="auth.login",
        resource_type="user",
        resource_id=user.id,
    )
    return tokens


@router.post("/auth/refresh")
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> dict:
    digest = hash_refresh_token(payload.refresh_token)
    stored = db.query(RefreshToken).filter(RefreshToken.token_hash == digest).first()
    now = datetime.now(timezone.utc)
    if stored is None or stored.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")
    expires_at = stored.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired.")

    user = db.get(User, stored.user_id)
    if user is None or user.status != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is inactive.")

    stored.revoked_at = now
    db.add(stored)
    db.commit()
    return _issue_tokens(db, user)


@router.post("/auth/logout")
def logout(
    payload: RefreshRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    digest = hash_refresh_token(payload.refresh_token)
    stored = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == digest, RefreshToken.user_id == user.id)
        .first()
    )
    if stored and stored.revoked_at is None:
        stored.revoked_at = datetime.now(timezone.utc)
        db.add(stored)
        db.commit()
    record_audit(db, user_id=user.id, action="auth.logout", resource_type="user", resource_id=user.id)
    return {"status": "logged_out"}


@router.get("/users/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "status": user.status,
    }


@router.get("/admin/users")
def list_users(
    _admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    users = db.query(User).order_by(User.id.asc()).all()
    return [
        {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "status": u.status}
        for u in users
    ]


@router.post("/admin/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered.")
    user = User(
        name=payload.name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        status="active",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    record_audit(
        db,
        user_id=admin.id,
        action="admin.user_created",
        resource_type="user",
        resource_id=user.id,
        detail={"role": user.role, "email": user.email},
    )
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role, "status": user.status}


@router.patch("/admin/users/{user_id}/status")
def update_user_status(
    user_id: int,
    payload: UpdateUserStatusRequest,
    admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.status = payload.status
    db.add(user)
    db.commit()
    record_audit(
        db,
        user_id=admin.id,
        action="admin.user_status_changed",
        resource_type="user",
        resource_id=user.id,
        detail={"status": user.status},
    )
    return {"id": user.id, "status": user.status}
