"""Matter management, collaborator assignment, and matter audit routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, record_audit, require_matter_access, require_roles
from app.core.storage import resolve_private_path
from app.db.models import AuditLog, Document, Matter, MatterMember, User
from app.db.session import get_db

router = APIRouter(prefix="/matters", tags=["matters"])


class CreateMatterRequest(BaseModel):
    title: str = Field(min_length=2, max_length=255)
    reference: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=4000)
    jurisdiction: str = Field(default="India", max_length=80)
    client_name: str = Field(default="", max_length=255)


class AddMemberRequest(BaseModel):
    user_email: str = Field(min_length=3, max_length=255)
    permission: str = Field(default="editor", pattern="^(owner|editor|viewer)$")


def _serialize_matter(matter: Matter, permission: str) -> dict:
    return {
        "id": matter.id,
        "title": matter.title,
        "reference": matter.reference,
        "description": matter.description,
        "jurisdiction": matter.jurisdiction,
        "client_name": matter.client_name,
        "status": matter.status,
        "permission": permission,
        "created_at": matter.created_at.isoformat(),
    }


@router.get("")
def list_matters(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = (
        db.query(Matter, MatterMember.permission)
        .join(MatterMember, MatterMember.matter_id == Matter.id)
        .filter(MatterMember.user_id == user.id)
        .order_by(Matter.created_at.desc())
        .all()
    )
    return [_serialize_matter(matter, perm) for matter, perm in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_matter(
    payload: CreateMatterRequest,
    user: User = Depends(require_roles("lawyer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    ref = payload.reference.strip()
    if db.query(Matter).filter(Matter.reference == ref).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Matter reference already exists.")

    matter = Matter(
        title=payload.title.strip(),
        reference=ref,
        description=payload.description.strip(),
        jurisdiction=payload.jurisdiction.strip(),
        client_name=payload.client_name.strip(),
        created_by=user.id,
    )
    db.add(matter)
    db.flush()
    db.add(
        MatterMember(
            matter_id=matter.id,
            user_id=user.id,
            permission="owner",
            added_by=user.id,
        )
    )
    db.commit()
    db.refresh(matter)
    record_audit(
        db,
        user_id=user.id,
        matter_id=matter.id,
        action="matter.created",
        resource_type="matter",
        resource_id=matter.id,
        detail={"reference": matter.reference},
    )
    return _serialize_matter(matter, "owner")


@router.get("/{matter_id}")
def get_matter(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    matter, membership = require_matter_access(matter_id, user, db, min_permission="viewer")
    return _serialize_matter(matter, membership.permission)


@router.delete("/{matter_id}")
def delete_matter(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    matter, _ = require_matter_access(matter_id, user, db, min_permission="owner")
    ref = matter.reference
    title = matter.title
    docs = db.query(Document).filter(Document.matter_id == matter_id).all()
    for doc in docs:
        try:
            resolve_private_path(doc.file_key).unlink(missing_ok=True)
        except Exception:
            pass

    db.delete(matter)
    db.commit()
    record_audit(
        db,
        user_id=user.id,
        matter_id=None,
        action="matter.deleted",
        resource_type="matter",
        resource_id=matter_id,
        detail={"reference": ref, "title": title},
    )
    return {"status": "deleted", "matter_id": matter_id}


@router.get("/{matter_id}/members")
def list_members(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_matter_access(matter_id, user, db, min_permission="viewer")
    rows = (
        db.query(MatterMember, User)
        .join(User, User.id == MatterMember.user_id)
        .filter(MatterMember.matter_id == matter_id)
        .all()
    )
    return [
        {
            "user_id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "permission": m.permission,
        }
        for m, u in rows
    ]


@router.post("/{matter_id}/members", status_code=status.HTTP_201_CREATED)
def add_member(
    matter_id: int,
    payload: AddMemberRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_matter_access(matter_id, user, db, min_permission="owner")
    target = db.query(User).filter(User.email == payload.user_email.strip().lower()).first()
    if target is None or target.status != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found.")

    existing = (
        db.query(MatterMember)
        .filter(MatterMember.matter_id == matter_id, MatterMember.user_id == target.id)
        .first()
    )
    if existing:
        existing.permission = payload.permission
        db.add(existing)
    else:
        db.add(
            MatterMember(
                matter_id=matter_id,
                user_id=target.id,
                permission=payload.permission,
                added_by=user.id,
            )
        )
    db.commit()
    record_audit(
        db,
        user_id=user.id,
        matter_id=matter_id,
        action="matter.member_assigned",
        resource_type="matter_member",
        resource_id=target.id,
        detail={"email": target.email, "permission": payload.permission},
    )
    return {
        "matter_id": matter_id,
        "user_id": target.id,
        "email": target.email,
        "permission": payload.permission,
    }


@router.get("/{matter_id}/audit")
def get_matter_audit(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_matter_access(matter_id, user, db, min_permission="viewer")
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.matter_id == matter_id)
        .order_by(AuditLog.id.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": log.id,
            "user_id": log.user_id,
            "action": log.action,
            "resource_type": log.resource_type,
            "resource_id": log.resource_id,
            "outcome": log.outcome,
            "detail": log.detail_json,
            "created_at": log.created_at.isoformat(),
        }
        for log in logs
    ]
