"""Tests for LangGraph orchestration, selective routing, finding review, and report approval."""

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
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(tmp_path / "private_uploads"))
    db_path = tmp_path / "test_workflow.db"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    with TestingSession() as db:
        db.add_all([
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


def _headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    tok = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_langgraph_selective_routing_review_and_approval(client: TestClient, monkeypatch):
    from app.agents import contractreview, doc_analysis, review_agent

    monkeypatch.setattr(
        doc_analysis,
        "analyse_metadata",
        lambda preamble, full_text: {
            "contract_type": "Services Agreement",
            "parties": [{"name": "Acme", "role": "Client"}],
            "governing_law": None,
            "jurisdiction": None,
        },
    )
    monkeypatch.setattr(
        doc_analysis,
        "classify_clauses",
        lambda clauses: [
            {**c, "analysis": {"type": "indemnity" if "Indemnity" in c["heading"] else "definitions", "summary": "Test", "obligations": [], "amounts": [], "periods": []}}
            for c in clauses
        ],
    )
    monkeypatch.setattr(
        contractreview,
        "triage_clauses",
        lambda clauses, user_party=None: [{"clause_id": "C2", "flagged": True, "severity": "high", "reason": "Uncapped"}],
    )
    monkeypatch.setattr(contractreview, "missing_clause_findings", lambda missing: [])
    monkeypatch.setattr(review_agent, "verify_citations_for_drafting", lambda findings, clauses: findings)
    monkeypatch.setattr(
        contractreview,
        "research_flagged",
        lambda clauses, flags, user_party=None: [
            {
                "clause_id": "C2",
                "clause_heading": "Indemnity",
                "type": "indemnity",
                "has_issue": True,
                "basis": "statutory",
                "severity": "high",
                "issue": "Uncapped indemnity",
                "explanation": "No liability cap is specified.",
                "suggested_fix": "Cap liability at 12 months of fees.",
                "evidence": {"Indian Contract Act s.124": "A contract by which one party promises to save the other..."},
                "citations": [{"act": "Indian Contract Act", "section": "124", "title": "Indemnity", "ref": "Indian Contract Act s.124"}],
                "retrieved": ["Indian Contract Act s.124"],
            }
        ],
    )
    monkeypatch.setattr(
        review_agent,
        "review",
        lambda findings, clauses: [{**f, "status": "verified"} for f in findings],
    )

    h_a = _headers(client, "lawyera@test.local", "LawyerA123!")
    h_b = _headers(client, "lawyerb@test.local", "LawyerB123!")
    h_clerk = _headers(client, "clerk@test.local", "Clerk1234!")

    matter_id = client.post(
        "/matters",
        json={"title": "Acme MSA", "reference": "MTR-WF-1"},
        headers=h_a,
    ).json()["id"]

    # Share with Clerk as editor (can upload/analyze, cannot review/approve)
    client.post(
        f"/matters/{matter_id}/members",
        json={"user_email": "clerk@test.local", "permission": "editor"},
        headers=h_a,
    )

    contract_text = b"1. Definitions\nTerm means 1 year.\n2. Indemnity\nVendor indemnifies Client without limit."
    doc_id = client.post(
        f"/matters/{matter_id}/documents",
        files={"file": ("msa.txt", contract_text, "text/plain")},
        headers=h_a,
    ).json()["id"]

    # Selective routing: metadata_only skips contract_review & evidence_validator
    meta_run = client.post(
        f"/documents/{doc_id}/analyze",
        json={"task": "metadata_only"},
        headers=h_a,
    )
    assert meta_run.status_code == 200
    assert meta_run.json()["steps"] == ["document_intelligence", "report_generator"]

    # A flagged clause runs research, validation, and the citation verifier
    full_run = client.post(
        f"/documents/{doc_id}/analyze",
        json={"task": "contract_review"},
        headers=h_a,
    )
    assert full_run.status_code == 200
    body = full_run.json()
    assert body["steps"] == [
        "document_intelligence",
        "risk_analysis",
        "legal_research",
        "evidence_validator",
        "citation_verifier",
        "report_generator",
    ]
    assert len(body["findings"]) == 1
    finding_id = body["findings"][0]["id"]
    report_id = body["report"]["id"]
    assert body["report"]["status"] == "draft"

    # Lawyer B is blocked from viewing/reviewing/approving
    assert client.get(f"/matters/{matter_id}/findings", headers=h_b).status_code == 403
    assert client.get(f"/matters/{matter_id}/reports", headers=h_b).status_code == 403
    assert client.post(f"/findings/{finding_id}/review", json={"decision": "accepted"}, headers=h_b).status_code == 403
    assert client.post(f"/reports/{report_id}/approve", json={}, headers=h_b).status_code == 403

    # Clerk cannot review findings or approve reports
    assert client.post(f"/findings/{finding_id}/review", json={"decision": "accepted"}, headers=h_clerk).status_code == 403
    assert client.post(f"/reports/{report_id}/approve", json={}, headers=h_clerk).status_code == 403

    # Lawyer A edits finding and approves report
    rev = client.post(
        f"/findings/{finding_id}/review",
        json={"decision": "edited", "edited_fix": "Cap indemnity at fees paid.", "comment": "Agreed"},
        headers=h_a,
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "edited"
    assert rev.json()["suggested_fix"] == "Cap indemnity at fees paid."

    app_res = client.post(
        f"/reports/{report_id}/approve",
        json={"comment": "Final approval"},
        headers=h_a,
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved"

    audit = client.get(f"/matters/{matter_id}/audit", headers=h_a).json()
    actions = {a["action"] for a in audit}
    assert {"document.analyzed", "finding.reviewed", "report.approved"}.issubset(actions)


def test_redline_endpoint_requires_verified_finding(client: TestClient, monkeypatch):
    import json

    from app.agents import contractreview, doc_analysis, drafting, review_agent

    monkeypatch.setattr(
        doc_analysis,
        "analyse_metadata",
        lambda preamble, full_text: {"contract_type": "Services Agreement", "parties": []},
    )
    monkeypatch.setattr(
        doc_analysis,
        "classify_clauses",
        lambda clauses: [{**c, "analysis": {"type": "indemnity"}} for c in clauses],
    )
    base = {
        "clause_heading": "Indemnity",
        "type": "indemnity",
        "has_issue": True,
        "basis": "statutory",
        "severity": "high",
        "explanation": "No liability cap is specified.",
        "suggested_fix": "Cap liability at 12 months of fees.",
        "citations": [{"ref": "Indian Contract Act s.124", "verdict": "supports"}],
    }
    monkeypatch.setattr(
        contractreview,
        "triage_clauses",
        lambda clauses, user_party=None: [{"clause_id": c["id"], "flagged": True} for c in clauses],
    )
    monkeypatch.setattr(contractreview, "missing_clause_findings", lambda missing: [])
    monkeypatch.setattr(review_agent, "verify_citations_for_drafting", lambda findings, clauses: findings)
    monkeypatch.setattr(
        contractreview,
        "research_flagged",
        lambda clauses, flags, user_party=None: [
            {**base, "clause_id": "C1", "issue": "Verified issue"},
            {**base, "clause_id": "C2", "issue": "Unverified issue", "citations": []},
        ],
    )
    monkeypatch.setattr(
        review_agent,
        "review",
        lambda findings, clauses: [
            {**f, "status": "verified" if f["issue"] == "Verified issue" else "needs_review"} for f in findings
        ],
    )
    monkeypatch.setattr(
        drafting,
        "cached_ask",
        lambda *a, **kw: json.dumps({"proposed_clause": "Capped indemnity.", "reason": "Cap added."}),
    )

    h_a = _headers(client, "lawyera@test.local", "LawyerA123!")
    h_b = _headers(client, "lawyerb@test.local", "LawyerB123!")
    matter_id = client.post("/matters", json={"title": "Gate", "reference": "MTR-GATE-1"}, headers=h_a).json()["id"]
    doc_id = client.post(
        f"/matters/{matter_id}/documents",
        files={"file": ("msa.txt", b"1. Indemnity\nVendor indemnifies.\n2. Indemnity\nWithout limit.", "text/plain")},
        headers=h_a,
    ).json()["id"]
    findings = client.post(f"/documents/{doc_id}/analyze", json={"task": "contract_review"}, headers=h_a).json()["findings"]
    by_issue = {f["issue"]: f for f in findings}
    assert by_issue["Verified issue"]["validation_status"] == "verified"
    assert by_issue["Unverified issue"]["validation_status"] == "needs_review"

    def redline(finding: dict, headers: dict):
        return client.post(
            "/drafting/redline",
            json={
                "finding_id": finding["id"],
                "original_clause": "Vendor indemnifies Client without limit.",
                "finding_issue": finding["issue"],
                "suggested_fix": finding["suggested_fix"],
            },
            headers=headers,
        )

    refused = redline(by_issue["Unverified issue"], h_a)
    assert refused.status_code == 409
    assert "Redraft refused" in refused.json()["detail"]

    assert redline(by_issue["Verified issue"], h_b).status_code == 403

    ok = redline(by_issue["Verified issue"], h_a)
    assert ok.status_code == 200
    assert ok.json()["proposed_clause"] == "Capped indemnity."


def test_analyze_surfaces_needs_human_review_and_withholds_redraft(client: TestClient, monkeypatch):
    import json

    from app.agents import contractreview, doc_analysis, drafting, legal_research, review_agent

    monkeypatch.setattr(doc_analysis, "analyse_metadata", lambda p, t: {"contract_type": "MSA", "parties": []})
    monkeypatch.setattr(doc_analysis, "classify_clauses",
                        lambda clauses: [{**c, "analysis": {"type": "indemnity"}} for c in clauses])
    monkeypatch.setattr(doc_analysis, "find_missing", lambda clauses, meta: [])
    monkeypatch.setattr(contractreview, "cached_ask",
                        lambda *a, **kw: json.dumps([{"clause_id": "C1", "flagged": True}]))
    source = "A contract by which one party promises to save the other from loss caused to him is a contract of indemnity."
    monkeypatch.setattr(contractreview, "review_clause", lambda clause, user_party=None: {
        "clause_id": clause["id"], "clause_heading": clause["heading"], "type": "indemnity", "has_issue": True,
        "basis": "statutory", "severity": "high", "issue": "Uncapped indemnity", "explanation": "No cap.",
        "suggested_fix": "Cap it.", "confidence": "high",
        "supporting_quote": "promises to save the other from loss caused to him",
        "evidence": {"Indian Contract Act s.124": source},
        "citations": [{"act": "Indian Contract Act", "section": "124", "ref": "Indian Contract Act s.124"}],
        "retrieved": ["Indian Contract Act s.124"],
    })
    monkeypatch.setattr(review_agent, "review", lambda findings, clauses: [
        {**f, "status": "verified", "citations": [{**c, "verdict": "supports"} for c in f["citations"]]} for f in findings])
    monkeypatch.setattr(legal_research, "cached_ask", lambda *a, **kw: '{"supported": true, "note": ""}')
    monkeypatch.setattr(drafting, "cached_ask",
                        lambda *a, **kw: json.dumps({"proposed_clause": "STILL UNCAPPED", "reason": "x"}))
    monkeypatch.setattr(drafting, "critique_redraft", lambda p, **kw: {"passed": False, "note": "Still uncapped."})

    h_a = _headers(client, "lawyera@test.local", "LawyerA123!")
    matter_id = client.post("/matters", json={"title": "NHR", "reference": "MTR-NHR-1"}, headers=h_a).json()["id"]
    doc_id = client.post(
        f"/matters/{matter_id}/documents",
        files={"file": ("msa.txt", b"1. Indemnity\nVendor indemnifies Client without limit.", "text/plain")},
        headers=h_a,
    ).json()["id"]
    body = client.post(f"/documents/{doc_id}/analyze", json={"task": "contract_review"}, headers=h_a).json()
    assert body["steps"].count("critic") == 3
    f = body["findings"][0]
    assert f["validation_status"] == "needs_human_review" and f["needs_human_review"] is True
    assert f["redraft"]["outcome"] == "needs_human_review" and f["redraft"]["proposed_clause"] is None
    assert "STILL UNCAPPED" not in body["report"]["content_md"]

    listed = client.get(f"/matters/{matter_id}/findings", headers=h_a).json()[0]
    assert listed["redraft"]["proposed_clause"] is None and listed["needs_human_review"] is True
    run = client.get(f"/analysis/{body['run_id']}", headers=h_a).json()
    assert run["state"]["needs_human_review"] == 1

    refused = client.post("/drafting/redline", json={
        "finding_id": f["id"], "original_clause": "Vendor indemnifies Client without limit.",
        "finding_issue": f["issue"], "suggested_fix": f["suggested_fix"],
    }, headers=h_a)
    assert refused.status_code == 409
