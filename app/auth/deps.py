"""FastAPI dependencies for authentication, RBAC, matter isolation, and auditing."""

from __future__ import annotations

from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.security import decode_access_token
from app.db.models import AuditLog, Matter, MatterMember, User
from app.db.session import get_db

_bearer = HTTPBearer(auto_error=False)

PERMISSION_RANK = {"viewer": 1, "editor": 2, "owner": 3}


def record_audit(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    resource_type: str,
    resource_id: str | int = "",
    matter_id: int | None = None,
    outcome: str = "success",
    detail: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            matter_id=matter_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            outcome=outcome,
            detail_json=detail or {},
        )
    )
    db.commit()


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    try:
        payload = decode_access_token(creds.credentials)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
        ) from exc

    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive or not found.",
        )
    return user


def require_roles(*allowed_roles: str):
    def _guard(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions.",
            )
        return user

    return _guard


def require_matter_access(
    matter_id: int,
    user: User,
    db: Session,
    *,
    min_permission: str = "viewer",
) -> tuple[Matter, MatterMember]:
    """Enforce deny-by-default matter membership and permission level."""
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Matter not found.")

    membership = (
        db.query(MatterMember)
        .filter(MatterMember.matter_id == matter_id, MatterMember.user_id == user.id)
        .first()
    )
    if membership is None:
        record_audit(
            db,
            user_id=user.id,
            matter_id=matter_id,
            action="matter.access_denied",
            resource_type="matter",
            resource_id=matter_id,
            outcome="denied",
            detail={"reason": "not_a_member"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this matter.",
        )

    if PERMISSION_RANK.get(membership.permission, 0) < PERMISSION_RANK[min_permission]:
        record_audit(
            db,
            user_id=user.id,
            matter_id=matter_id,
            action="matter.access_denied",
            resource_type="matter",
            resource_id=matter_id,
            outcome="denied",
            detail={"required": min_permission, "actual": membership.permission},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires {min_permission} permission on this matter.",
        )

    return matter, membership
