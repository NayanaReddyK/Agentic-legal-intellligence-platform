"""DocuSign e-signature for lawyer-approved drafts, with the DocuSign client mocked (no live calls)."""

from __future__ import annotations

import io

import pytest
from docx import Document
from docx.shared import RGBColor
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents import drafting
from app.auth.security import hash_password
from app.core import docusign
from app.db.models import AuditLog, SignatureEnvelope, User
from app.db.session import Base, get_db
from app.main import app

SIGNERS = [{"name": "Party A Signatory", "email": "a@example.com"}, {"name": "Party B Signatory", "email": "b@example.com"}]


class FakeDocuSign:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.status = "sent"

    def create_envelope(self, **kwargs):
        self.sent.append(kwargs)
        return {"envelope_id": f"env-{len(self.sent)}", "status": "sent", "status_changed_at": None}

    def get_envelope(self, envelope_id: str):
        return {"envelope_id": envelope_id, "status": self.status, "status_changed_at": None, "completed_at": None}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for name in docusign.REQUIRED_ENV:
        monkeypatch.delenv(name, raising=False)
    engine = create_engine(f"sqlite:///{tmp_path / 'test_esign.db'}", connect_args={"check_same_thread": False}, future=True)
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

    fake = FakeDocuSign()
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc, TestingSession, fake, monkeypatch
    app.dependency_overrides.clear()


def _headers(client: TestClient, email: str, password: str) -> dict:
    tok = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _matter_with_draft(client: TestClient, h: dict, *, approve: bool) -> tuple[int, int]:
    matter = client.post("/matters", json={"title": "NDA", "reference": "MTR-ESIGN-1"}, headers=h).json()
    slots = {s: f"value-{s}" for s in drafting.load_drafting_library()["templates"]["NDA-MUTUAL-01"]["slots"]}
    draft_md = drafting.generate_document_draft("NDA-MUTUAL-01", slots)["draft_md"]
    saved = client.post(f"/matters/{matter['id']}/drafts", json={"title": "Mutual NDA", "content_md": draft_md}, headers=h)
    assert saved.status_code == 200, saved.text
    assert saved.json()["kind"] == "draft" and saved.json()["status"] == "draft"
    if approve:
        assert client.post(f"/reports/{saved.json()['id']}/approve", json={}, headers=h).status_code == 200
    return matter["id"], saved.json()["id"]


def _configure(monkeypatch, fake: FakeDocuSign) -> None:
    monkeypatch.setattr(docusign, "get_client", lambda: fake)


def test_refuses_unapproved_draft(env) -> None:
    client, _, fake, monkeypatch = env
    _configure(monkeypatch, fake)
    h = _headers(client, "lawyera@test.local", "LawyerA123!")
    _, report_id = _matter_with_draft(client, h, approve=False)

    res = client.post(f"/reports/{report_id}/signature", json={"signers": SIGNERS}, headers=h)
    assert res.status_code == 409
    assert "not been approved" in res.json()["detail"]
    assert fake.sent == []


def test_refuses_non_editor(env) -> None:
    client, _, fake, monkeypatch = env
    _configure(monkeypatch, fake)
    h_a = _headers(client, "lawyera@test.local", "LawyerA123!")
    h_b = _headers(client, "lawyerb@test.local", "LawyerB123!")
    matter_id, report_id = _matter_with_draft(client, h_a, approve=True)

    assert client.post(f"/reports/{report_id}/signature", json={"signers": SIGNERS}, headers=h_b).status_code == 403
    client.post(f"/matters/{matter_id}/members", json={"user_email": "lawyerb@test.local", "permission": "viewer"}, headers=h_a)
    res = client.post(f"/reports/{report_id}/signature", json={"signers": SIGNERS}, headers=h_b)
    assert res.status_code == 403
    assert fake.sent == []


def test_refuses_analysis_review_report(env) -> None:
    client, Session, fake, monkeypatch = env
    _configure(monkeypatch, fake)
    h = _headers(client, "lawyera@test.local", "LawyerA123!")
    matter_id, report_id = _matter_with_draft(client, h, approve=True)
    from app.db.models import Report

    with Session() as db:
        db.get(Report, report_id).kind = "review"
        db.commit()
    assert client.post(f"/reports/{report_id}/signature", json={"signers": SIGNERS}, headers=h).status_code == 409


def test_sends_approved_draft_and_refreshes_status(env) -> None:
    client, Session, fake, monkeypatch = env
    _configure(monkeypatch, fake)
    h = _headers(client, "lawyera@test.local", "LawyerA123!")
    matter_id, report_id = _matter_with_draft(client, h, approve=True)

    res = client.post(f"/reports/{report_id}/signature", json={"signers": SIGNERS}, headers=h)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["envelope_id"] == "env-1"
    assert body["status"] == "sent"
    assert body["signers"] == SIGNERS
    assert body["sent_at"] and body["completed_at"] is None

    call = fake.sent[0]
    assert call["signers"] == SIGNERS
    assert call["document_name"].endswith(".docx")
    text = "\n".join(p.text for p in Document(io.BytesIO(call["document_bytes"])).paragraphs)
    assert "DRAFT: for lawyer review" in text
    assert "lawyer approval" in text
    assert "Approved for signature by Lawyer A" in text
    assert "/sn1/" in text and "/sn2/" in text
    assert "**" not in text and "`" not in text
    paras = Document(io.BytesIO(call["document_bytes"])).paragraphs
    party = next(p for p in paras if p.text.startswith("For value-party_a_name"))
    assert [r.text for r in party.runs if r.bold] == ["value-party_a_name"]
    sig = next(p for p in paras if "/sn1/" in p.text)
    date = next(p for p in paras if "/ds1/" in p.text)
    assert sig is not date and "Date" not in sig.text
    assert sig.paragraph_format.space_before.pt >= 50
    assert all(r.font.color.rgb == RGBColor(0xFF, 0xFF, 0xFF) for p in (sig, date) for r in p.runs if r.text.startswith(("/sn", "/ds")))

    listed = client.get(f"/matters/{matter_id}/signatures", headers=h).json()
    assert [e["envelope_id"] for e in listed] == ["env-1"]

    fake.status = "completed"
    refreshed = client.post(f"/signatures/{body['id']}/refresh", headers=h)
    assert refreshed.status_code == 200
    assert refreshed.json()["status"] == "completed"
    assert refreshed.json()["completed_at"] is not None

    with Session() as db:
        stored = db.query(SignatureEnvelope).one()
        assert stored.status == "completed" and stored.report_id == report_id
        actions = [a.action for a in db.query(AuditLog).filter(AuditLog.matter_id == matter_id)]
        assert "signature.sent" in actions
        assert "signature.status_changed" in actions


def test_signing_docx_has_no_signatory_placeholders_even_for_legacy_drafts() -> None:
    from types import SimpleNamespace

    from app.api.signatures import build_signing_docx

    slots = {s: f"value-{s}" for s in drafting.load_drafting_library()["templates"]["NDA-MUTUAL-01"]["slots"]}
    fresh = drafting.generate_document_draft("NDA-MUTUAL-01", slots)
    assert "signatory_" not in fresh["draft_md"] and fresh["consistency_passed"]

    legacy_md = fresh["draft_md"].replace(
        "**value-party_a_name**: ______________________",
        "**value-party_a_name**: ______________________ (Name & Designation: [●: signatory_a])",
    )
    assert "[●: signatory_a]" in legacy_md
    report = SimpleNamespace(title="Mutual NDA", content_md=legacy_md, approved_at=None)
    text = "\n".join(p.text for p in Document(io.BytesIO(build_signing_docx(report, SIGNERS[:1], "Lawyer A"))).paragraphs)
    assert "[●" not in text and "Designation" not in text
    assert "For value-party_a_name: ______________________" in text


def test_reports_not_configured_when_env_missing(env) -> None:
    client, _, _, _ = env
    h = _headers(client, "lawyera@test.local", "LawyerA123!")
    _, report_id = _matter_with_draft(client, h, approve=True)

    status = client.get("/esign/status", headers=h).json()
    assert status["configured"] is False
    res = client.post(f"/reports/{report_id}/signature", json={"signers": SIGNERS}, headers=h)
    assert res.status_code == 503
    assert "not configured" in res.json()["detail"]
    with pytest.raises(docusign.DocuSignNotConfigured):
        docusign.get_client()


def test_load_config_reads_env_with_demo_defaults(tmp_path, monkeypatch) -> None:
    key = tmp_path / "private.key"
    key.write_text("placeholder", encoding="utf-8")
    monkeypatch.setenv("DOCUSIGN_INTEGRATION_KEY", "ik")
    monkeypatch.setenv("DOCUSIGN_USER_ID", "uid")
    monkeypatch.setenv("DOCUSIGN_ACCOUNT_ID", "acct")
    monkeypatch.setenv("DOCUSIGN_PRIVATE_KEY_PATH", str(key))
    monkeypatch.delenv("DOCUSIGN_BASE_PATH", raising=False)
    monkeypatch.delenv("DOCUSIGN_OAUTH_HOST", raising=False)
    cfg = docusign.load_config()
    assert cfg is not None
    assert cfg.base_path == "https://demo.docusign.net/restapi"
    assert cfg.oauth_host == "account-d.docusign.com"
    monkeypatch.setenv("DOCUSIGN_PRIVATE_KEY_PATH", str(tmp_path / "missing.key"))
    assert docusign.load_config() is None


def test_client_uses_jwt_grant_and_envelope_api(tmp_path, monkeypatch) -> None:
    pytest.importorskip("cryptography", reason="RS256 JWT signing needs the cryptography package")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    key = tmp_path / "private.key"
    key.write_bytes(pem)
    cfg = docusign.DocuSignConfig("ik", "uid", "acct", str(key), docusign.DEFAULT_BASE_PATH, docusign.DEFAULT_OAUTH_HOST)
    calls: list[tuple[str, str, dict]] = []

    class Resp:
        def __init__(self, code: int, body: dict) -> None:
            self.status_code, self._body, self.text = code, body, ""

        def json(self):
            return self._body

    def fake_post(url, data=None, timeout=None):
        calls.append(("POST", url, data))
        return Resp(200, {"access_token": "tok", "expires_in": 3600})

    def fake_request(method, url, headers=None, timeout=None, json=None):
        calls.append((method, url, json or {}))
        assert headers["Authorization"] == "Bearer tok"
        if method == "POST":
            return Resp(201, {"envelopeId": "abc", "status": "sent"})
        return Resp(200, {"status": "delivered"})

    monkeypatch.setattr(docusign.requests, "post", fake_post)
    monkeypatch.setattr(docusign.requests, "request", fake_request)
    c = docusign.DocuSignClient(cfg)
    sent = c.create_envelope(document_bytes=b"docx", document_name="d.docx", email_subject="Sign", signers=SIGNERS)
    assert sent["envelope_id"] == "abc"
    assert c.get_envelope("abc")["status"] == "delivered"

    assert calls[0][1] == "https://account-d.docusign.com/oauth/token"
    assert calls[0][2]["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    assert sum(1 for c_ in calls if c_[1].endswith("/oauth/token")) == 1
    assert calls[1][1] == "https://demo.docusign.net/restapi/v2.1/accounts/acct/envelopes"
    signers = calls[1][2]["recipients"]["signers"]
    assert [s["email"] for s in signers] == ["a@example.com", "b@example.com"]
    sign_tab = signers[1]["tabs"]["signHereTabs"][0]
    date_tab = signers[1]["tabs"]["dateSignedTabs"][0]
    assert sign_tab["anchorString"] == "/sn2/" and date_tab["anchorString"] == "/ds2/"
    assert sign_tab["anchorYOffset"] == str(docusign.SIGN_HERE_ANCHOR_Y_OFFSET)
    assert {"anchorXOffset", "anchorYOffset"} <= sign_tab.keys() & date_tab.keys()
