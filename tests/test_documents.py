"""Tests for matter document upload, versioning, page-aware parsing, download, and RBAC isolation."""

from __future__ import annotations

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth.security import hash_password
from app.db.models import User
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(tmp_path / "private_uploads"))
    db_path = tmp_path / "test_docs.db"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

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


def _make_two_page_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "SERVICES AGREEMENT\n1. Definitions\nTerm means 12 months.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "2. Indemnity\nVendor shall indemnify Client without limit.")
    return doc.tobytes()


def test_document_upload_page_parsing_versioning_and_isolation(client: TestClient):
    h_a = _headers(client, "lawyera@test.local", "LawyerA123!")
    h_b = _headers(client, "lawyerb@test.local", "LawyerB123!")

    matter_id = client.post(
        "/matters",
        json={"title": "SaaS Deal", "reference": "MTR-DOC-1"},
        headers=h_a,
    ).json()["id"]

    # Reject unsupported file types
    bad = client.post(
        f"/matters/{matter_id}/documents",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        headers=h_a,
    )
    assert bad.status_code == 400

    # Upload 2-page PDF and verify page-aware clause extraction
    pdf_bytes = _make_two_page_pdf()
    up1 = client.post(
        f"/matters/{matter_id}/documents",
        files={"file": ("agreement.pdf", pdf_bytes, "application/pdf")},
        data={"title": "Master Agreement", "doc_type": "contract"},
        headers=h_a,
    )
    assert up1.status_code == 201
    d1 = up1.json()
    assert d1["version"] == 1
    assert d1["page_count"] == 2
    assert d1["clause_count"] == 2
    assert d1["clauses"][0]["page_start"] == 1
    assert d1["clauses"][1]["page_start"] == 2

    # Re-uploading same filename increments version
    up2 = client.post(
        f"/matters/{matter_id}/documents",
        files={"file": ("agreement.pdf", pdf_bytes, "application/pdf")},
        headers=h_a,
    )
    assert up2.status_code == 201
    assert up2.json()["version"] == 2

    # Lawyer B cannot list, upload, inspect, or download Lawyer A's documents
    doc_id = d1["id"]
    assert client.get(f"/matters/{matter_id}/documents", headers=h_b).status_code == 403
    assert (
        client.post(
            f"/matters/{matter_id}/documents",
            files={"file": ("hack.txt", b"1. Test\nHello", "text/plain")},
            headers=h_b,
        ).status_code
        == 403
    )
    assert client.get(f"/documents/{doc_id}", headers=h_b).status_code == 403
    assert client.get(f"/documents/{doc_id}/download", headers=h_b).status_code == 403

    # Lawyer A can download and audit trail captures upload + download
    dl = client.get(f"/documents/{doc_id}/download", headers=h_a)
    assert dl.status_code == 200
    assert dl.content == pdf_bytes

    audit = client.get(f"/matters/{matter_id}/audit", headers=h_a).json()
    actions = {a["action"] for a in audit}
    assert "document.uploaded" in actions
    assert "document.downloaded" in actions
