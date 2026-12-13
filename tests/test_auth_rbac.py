"""Automated tests for authentication, RBAC roles, and matter-level isolation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth.security import hash_password
from app.db.models import User
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def client(tmp_path):
    db_path = tmp_path / "test_rbac.db"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    with TestingSession() as db:
        db.add_all([
            User(name="Admin", email="admin@test.local", password_hash=hash_password("Admin1234!"), role="admin"),
            User(name="Lawyer A", email="lawyera@test.local", password_hash=hash_password("LawyerA123!"), role="lawyer"),
            User(name="Lawyer B", email="lawyerb@test.local", password_hash=hash_password("LawyerB123!"), role="lawyer"),
            User(name="Clerk", email="clerk@test.local", password_hash=hash_password("Clerk1234!"), role="clerk"),
        ])
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def _login(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return res.json()


def test_auth_login_refresh_and_logout(client: TestClient):
    tokens = _login(client, "lawyera@test.local", "LawyerA123!")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    me = client.get("/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "lawyer"

    refreshed = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    new_refresh = refreshed.json()["refresh_token"]

    # Old refresh token was rotated (revoked)
    reuse = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reuse.status_code == 401

    # Logout revokes the new refresh token
    out = client.post("/auth/logout", json={"refresh_token": new_refresh}, headers=headers)
    assert out.status_code == 200
    after_logout = client.post("/auth/refresh", json={"refresh_token": new_refresh})
    assert after_logout.status_code == 401


def test_rbac_role_boundaries(client: TestClient):
    clerk_tok = _login(client, "clerk@test.local", "Clerk1234!")["access_token"]
    lawyer_tok = _login(client, "lawyera@test.local", "LawyerA123!")["access_token"]
    admin_tok = _login(client, "admin@test.local", "Admin1234!")["access_token"]

    # Clerk cannot create matters
    r = client.post(
        "/matters",
        json={"title": "Test", "reference": "M-1"},
        headers={"Authorization": f"Bearer {clerk_tok}"},
    )
    assert r.status_code == 403

    # Lawyer cannot access admin user listing
    assert client.get("/admin/users", headers={"Authorization": f"Bearer {lawyer_tok}"}).status_code == 403

    # Admin can list users
    assert client.get("/admin/users", headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 200


def test_matter_isolation_between_lawyers(client: TestClient):
    tok_a = _login(client, "lawyera@test.local", "LawyerA123!")["access_token"]
    tok_b = _login(client, "lawyerb@test.local", "LawyerB123!")["access_token"]
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}

    # Lawyer A creates a matter
    created = client.post(
        "/matters",
        json={"title": "Acme NDA", "reference": "MTR-ACME-1", "client_name": "Acme"},
        headers=h_a,
    )
    assert created.status_code == 201
    matter_id = created.json()["id"]

    # Lawyer B cannot see it in list or access it directly
    assert client.get("/matters", headers=h_b).json() == []
    assert client.get(f"/matters/{matter_id}", headers=h_b).status_code == 403
    assert client.get(f"/matters/{matter_id}/members", headers=h_b).status_code == 403
    assert client.get(f"/matters/{matter_id}/audit", headers=h_b).status_code == 403

    # Lawyer A shares matter with Lawyer B as viewer
    share = client.post(
        f"/matters/{matter_id}/members",
        json={"user_email": "lawyerb@test.local", "permission": "viewer"},
        headers=h_a,
    )
    assert share.status_code == 201

    # Now Lawyer B can read the matter, but cannot add members (requires owner)
    assert client.get(f"/matters/{matter_id}", headers=h_b).status_code == 200
    assert (
        client.post(
            f"/matters/{matter_id}/members",
            json={"user_email": "clerk@test.local", "permission": "viewer"},
            headers=h_b,
        ).status_code
        == 403
    )

    # Audit trail recorded the denied attempts and sharing
    audit = client.get(f"/matters/{matter_id}/audit", headers=h_a).json()
    actions = {entry["action"] for entry in audit}
    assert "matter.created" in actions
    assert "matter.access_denied" in actions
    assert "matter.member_assigned" in actions
