"""Idempotent seed script for local development and demo accounts."""

from __future__ import annotations

from app.auth.security import hash_password
from app.db.models import Matter, MatterMember, User
from app.db.session import SessionLocal, init_db


DEMO_USERS = [
    ("Admin User", "admin@nyaya.local", "AdminPass123!", "admin"),
    ("Lawyer A", "lawyer_a@nyaya.local", "LawyerAPass123!", "lawyer"),
    ("Lawyer B", "lawyer_b@nyaya.local", "LawyerBPass123!", "lawyer"),
    ("Clerk User", "clerk@nyaya.local", "ClerkPass123!", "clerk"),
]


def seed() -> None:
    init_db()
    db = SessionLocal()
    try:
        users_by_email: dict[str, User] = {}
        for name, email, pw, role in DEMO_USERS:
            user = db.query(User).filter(User.email == email).first()
            if user is None:
                user = User(
                    name=name,
                    email=email,
                    password_hash=hash_password(pw),
                    role=role,
                    status="active",
                )
                db.add(user)
                db.flush()
            users_by_email[email] = user

        demo_matters = [
            (
                "MTR-2026-001",
                "Acme Services Agreement Review",
                "Commercial SaaS and indemnity review under Indian Contract Act.",
                "Acme Corp",
                users_by_email["lawyer_a@nyaya.local"],
            ),
            (
                "MTR-2026-002",
                "Beta Employment & Non-Compete Matter",
                "Executive employment agreement and post-termination restrictions.",
                "Beta Labs",
                users_by_email["lawyer_b@nyaya.local"],
            ),
        ]
        for ref, title, desc, client, owner in demo_matters:
            matter = db.query(Matter).filter(Matter.reference == ref).first()
            if matter is None:
                matter = Matter(
                    title=title,
                    reference=ref,
                    description=desc,
                    jurisdiction="India",
                    client_name=client,
                    created_by=owner.id,
                )
                db.add(matter)
                db.flush()
                db.add(
                    MatterMember(
                        matter_id=matter.id,
                        user_id=owner.id,
                        permission="owner",
                        added_by=owner.id,
                    )
                )
        db.commit()
        print("Seeded demo users and matters successfully.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
