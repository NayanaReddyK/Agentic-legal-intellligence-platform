"""Tests for persisted legal research history and lawyer feedback."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents import legal_research
from app.auth.security import hash_password
from app.db.models import User
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test_research_history.db"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr("app.main.init_db", lambda: None)

    with TestingSession() as db:
        db.add_all([
            User(name="Lawyer A", email="lawyera@test.local", password_hash=hash_password("LawyerA123!"), role="lawyer"),
            User(name="Lawyer B", email="lawyerb@test.local", password_hash=hash_password("LawyerB123!"), role="lawyer"),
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


def _headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    tok = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_research_is_persisted_and_feedback_isolated(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        legal_research,
        "answer_legal_question",
        lambda q, k=5: {
            "question": q,
            "answer": "Section 177 requires an Audit Committee for prescribed classes.",
            "limitation": "",
            "citations": [],
            "abstained": True,
            "citation_quote_check": "none_verified",
            "retrieved_count": 1,
            "workflow": [{"name": "Scope", "status": "complete", "detail": "Local corpus"}],
        },
    )

    h_a = _headers(client, "lawyera@test.local", "LawyerA123!")
    h_b = _headers(client, "lawyerb@test.local", "LawyerB123!")

    res = client.post("/api/research", json={"question": "When is an audit committee required?"}, headers=h_a)
    assert res.status_code == 200
    body = res.json()
    rid = body["research_id"]
    assert isinstance(rid, int)

    hist_a = client.get("/api/research/history", headers=h_a)
    assert hist_a.status_code == 200
    assert len(hist_a.json()) == 1
    assert hist_a.json()[0]["research_id"] == rid

    hist_b = client.get("/api/research/history", headers=h_b)
    assert hist_b.status_code == 200
    assert hist_b.json() == []

    fb_b = client.post(f"/api/research/{rid}/feedback", json={"feedback": "helpful"}, headers=h_b)
    assert fb_b.status_code == 404

    fb_a = client.post(
        f"/api/research/{rid}/feedback",
        json={"feedback": "helpful", "comment": "Accurate summary"},
        headers=h_a,
    )
    assert fb_a.status_code == 200
    assert fb_a.json()["feedback"] == "helpful"
