"""Tests for per-document summaries and document-grounded Q&A (mocked LLM)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents import doc_insights
from app.auth.security import hash_password
from app.db.models import Finding, User
from app.db.session import Base, get_db
from app.main import app

CONTRACT = """SERVICES AGREEMENT
This Agreement is made between Acme Private Limited (the Client) and Beta Services LLP (the Vendor).
1. Term
This Agreement shall remain in force for twelve (12) months from the Effective Date.
2. Fees
The Client shall pay the Vendor INR 5,00,000 per month within thirty (30) days of receiving an invoice.
3. Services
The Vendor shall provide software maintenance services described in Schedule A with reasonable skill.
4. Confidentiality
Each party shall keep the other party's confidential information secret during and after the term.
5. Indemnity
The Vendor shall indemnify the Client against all losses without any limit.
6. Termination
Either party may terminate this Agreement by giving sixty (60) days written notice to the other party.
7. Governing Law
This Agreement shall be governed by the laws of India and courts at Bengaluru shall have jurisdiction.
"""

SUMMARY_REPLY = {
    "overview": "A one-year software maintenance contract between Acme and Beta.",
    "parties": [{"name": "Acme Private Limited", "role": "Client"}, {"name": "Beta Services LLP", "role": "Vendor"}],
    "term": {"text": "Twelve months from the Effective Date.", "clause_refs": ["C1", "C99"]},
    "payment": {"text": "INR 5,00,000 a month, due 30 days after invoice.", "clause_refs": ["C2"]},
    "key_obligations": [{"party": "Vendor", "obligation": "Provide maintenance services.", "clause_refs": ["C3"]}],
    "termination": {"text": "Either party on 60 days' written notice.", "clause_refs": ["C6"]},
    "risks": [{"risk": "Uncapped vendor indemnity.", "severity": "high", "clause_refs": ["C5"]}],
}

GOOD_QUOTE = "Either party may terminate this Agreement by giving sixty (60) days written notice"


def _source_id_for(prompt: str, clause_word: str) -> str:
    for block in prompt.split("\n\n"):
        if block.startswith("[D") and clause_word in block:
            return block[1:block.index("]")]
    raise AssertionError(f"{clause_word} passage not retrieved")


class FakeLLM:
    """Dispatches on system prompt: summary, Q&A synthesis, or the support verifier."""

    def __init__(self, qa=None, verifier=None):
        self.qa = qa
        self.verifier = verifier if verifier is not None else {"supported": True, "note": ""}
        self.calls: list[str] = []

    def __call__(self, prompt, system="", max_tokens=0, **_):
        if system == doc_insights.SUMMARY_SYSTEM:
            self.calls.append("summary")
            return json.dumps(SUMMARY_REPLY)
        if system == doc_insights.QA_SYSTEM:
            self.calls.append("qa")
            self.last_qa_prompt = prompt
            return json.dumps(self.qa(prompt) if callable(self.qa) else self.qa)
        self.calls.append("verifier")
        assert max_tokens >= 800
        return self.verifier if isinstance(self.verifier, str) else json.dumps(self.verifier)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(tmp_path / "private_uploads"))
    monkeypatch.setattr("app.main.init_db", lambda: None)
    monkeypatch.setattr(doc_insights, "_dense_ranking", lambda q, chunks: None)
    engine = create_engine(f"sqlite:///{tmp_path / 'insights.db'}", connect_args={"check_same_thread": False}, future=True)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with TestingSession() as db:
        db.add_all([
            User(name="Lawyer A", email="lawyera@test.local", password_hash=hash_password("LawyerA123!"), role="lawyer"),
            User(name="Lawyer B", email="lawyerb@test.local", password_hash=hash_password("LawyerB123!"), role="lawyer"),
            User(name="Clerk C", email="clerkc@test.local", password_hash=hash_password("ClerkC123!"), role="clerk"),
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
        h_a = _headers(tc, "lawyera@test.local", "LawyerA123!")
        matter_id = tc.post("/matters", json={"title": "Services", "reference": "MTR-INS-1"}, headers=h_a).json()["id"]
        doc = tc.post(
            f"/matters/{matter_id}/documents",
            files={"file": ("services.txt", CONTRACT.encode(), "text/plain")},
            headers=h_a,
        ).json()
        yield {"client": tc, "session": TestingSession, "h_a": h_a, "matter_id": matter_id, "doc": doc}
    app.dependency_overrides.clear()


def _headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    tok = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _url(env, suffix: str) -> str:
    return f"/matters/{env['matter_id']}/documents/{env['doc']['id']}/{suffix}"


def test_summary_generated_stored_and_uses_model_risks_without_findings(env, monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(doc_insights, "_robust_ask", fake)
    c, h = env["client"], env["h_a"]

    assert c.get(_url(env, "summary"), headers=h).json()["summary"] is None
    res = c.post(_url(env, "summary"), headers=h)
    assert res.status_code == 200
    summary = res.json()["summary"]
    assert summary["parties"][0]["name"] == "Acme Private Limited"
    assert summary["term"]["clause_refs"] == ["C1"]  # unknown clause id C99 dropped
    assert summary["risks_source"] == "model"
    assert summary["risks"][0]["risk"] == "Uncapped vendor indemnity."

    stored = c.get(_url(env, "summary"), headers=h).json()["summary"]
    assert stored["payment"]["text"].startswith("INR 5,00,000")
    actions = {a["action"] for a in c.get(f"/matters/{env['matter_id']}/audit", headers=h).json()}
    assert "document.summary_generated" in actions


def test_summary_reuses_review_findings_deduped_and_without_rejected(env, monkeypatch):
    monkeypatch.setattr(doc_insights, "_robust_ask", FakeLLM())
    with env["session"]() as db:
        common = {"matter_id": env["matter_id"], "document_id": env["doc"]["id"]}
        db.add_all([
            Finding(**common, clause_id="C5", issue="Unlimited indemnity", severity="high", status="accepted"),
            Finding(**common, clause_id="C5", issue="Unlimited indemnity", severity="high", status="pending"),
            Finding(**common, clause_id="C6", issue="Short notice period", severity="low", status="pending"),
            Finding(**common, clause_id="C4", issue="Rejected concern", severity="critical", status="rejected"),
            # Orphans of an earlier, deleted document that had the same id.
            Finding(matter_id=env["matter_id"] + 100, document_id=env["doc"]["id"], clause_id="C1",
                    issue="Orphan from another matter", severity="critical", status="accepted"),
            Finding(**common, clause_id="C1", issue="Orphan from before upload", severity="critical",
                    status="accepted", created_at=datetime(2000, 1, 1, tzinfo=timezone.utc)),
        ])
        db.commit()
    summary = env["client"].post(_url(env, "summary"), headers=env["h_a"]).json()["summary"]
    assert summary["risks_source"] == "review_findings"
    assert [r["risk"] for r in summary["risks"]] == ["Unlimited indemnity", "Short notice period"]
    assert summary["risks"][0]["review_status"] == "accepted"


def test_insight_endpoints_enforce_auth_rbac_and_matter_ownership(env, monkeypatch):
    monkeypatch.setattr(doc_insights, "_robust_ask", FakeLLM(qa={"answer": "x", "document_citations": [], "law_citations": []}))
    c, h_a = env["client"], env["h_a"]
    h_b = _headers(c, "lawyerb@test.local", "LawyerB123!")
    h_c = _headers(c, "clerkc@test.local", "ClerkC123!")
    ask = {"question": "How can the agreement be terminated?", "law_mode": "off"}

    assert c.get(_url(env, "summary")).status_code == 401
    assert c.post(_url(env, "ask"), json=ask).status_code == 401
    # Non-member is denied on every route.
    assert c.get(_url(env, "summary"), headers=h_b).status_code == 403
    assert c.post(_url(env, "summary"), headers=h_b).status_code == 403
    assert c.post(_url(env, "ask"), json=ask, headers=h_b).status_code == 403

    # Viewer may read the summary and ask, but not generate a summary.
    assert c.post(
        f"/matters/{env['matter_id']}/members", json={"user_email": "clerkc@test.local", "permission": "viewer"}, headers=h_a
    ).status_code == 201
    assert c.get(_url(env, "summary"), headers=h_c).status_code == 200
    assert c.post(_url(env, "summary"), headers=h_c).status_code == 403
    assert c.post(_url(env, "ask"), json=ask, headers=h_c).status_code == 200

    # A document cannot be reached through a matter it does not belong to.
    other = c.post("/matters", json={"title": "Other", "reference": "MTR-INS-2"}, headers=h_b).json()["id"]
    assert c.get(f"/matters/{other}/documents/{env['doc']['id']}/summary", headers=h_b).status_code == 404
    assert c.post(f"/matters/{other}/documents/{env['doc']['id']}/ask", json=ask, headers=h_b).status_code == 404
    assert c.post(f"/matters/{env['matter_id']}/documents/99999/ask", json=ask, headers=h_a).status_code == 404


def test_ask_returns_grounded_answer_with_verified_clause_quotes(env, monkeypatch):
    fake = FakeLLM(qa=lambda prompt: {
        "answer": "Either party can end the agreement with 60 days' written notice (Clause 6).",
        "document_citations": [{"source_id": _source_id_for(prompt, "Termination"), "quote": GOOD_QUOTE}],
        "law_citations": [],
        "limitation": "",
    })
    monkeypatch.setattr(doc_insights, "_robust_ask", fake)
    res = env["client"].post(
        _url(env, "ask"), json={"question": "How can the agreement be terminated?", "law_mode": "off"}, headers=env["h_a"]
    )
    assert res.status_code == 200
    body = res.json()
    assert body["answer_status"] == "grounded"
    assert body["answer"].startswith("Either party")
    assert body["document_citations"][0]["clause_id"] == "C6"
    assert body["document_citations"][0]["quote_verified"] is True
    assert body["law_citations"] == [] and body["law_consulted"] is False
    assert fake.calls == ["qa", "verifier"]
    assert "STATUTE" not in fake.last_qa_prompt


def test_ask_withholds_fabricated_quote(env, monkeypatch):
    fake = FakeLLM(qa=lambda prompt: {
        "answer": "Termination requires 10 days' notice.",
        "document_citations": [{"source_id": "D1", "quote": "terminate on ten days notice without any cause at all"}],
        "law_citations": [],
    })
    monkeypatch.setattr(doc_insights, "_robust_ask", fake)
    body = env["client"].post(
        _url(env, "ask"), json={"question": "How can the agreement be terminated?", "law_mode": "off"}, headers=env["h_a"]
    ).json()
    assert body["answer_status"] == "withheld"
    assert body["answer"].startswith("Answer withheld")
    assert "matched the document text" in body["withheld_reason"]
    assert body["document_citations"] == []
    assert "verifier" not in fake.calls


@pytest.mark.parametrize(
    ("verifier", "reason"),
    [({"supported": False, "note": "adds a penalty"}, "found claims not established"), ("", "could not be completed")],
)
def test_ask_withholds_when_support_verifier_fails(env, monkeypatch, verifier, reason):
    monkeypatch.setattr(doc_insights.llm, "ask", lambda *a, **k: "")
    fake = FakeLLM(
        qa=lambda prompt: {
            "answer": "Either party may terminate on 60 days' notice and must pay a penalty.",
            "document_citations": [{"source_id": _source_id_for(prompt, "Termination"), "quote": GOOD_QUOTE}],
            "law_citations": [],
        },
        verifier=verifier,
    )
    monkeypatch.setattr(doc_insights, "_robust_ask", fake)
    body = env["client"].post(
        _url(env, "ask"), json={"question": "How can the agreement be terminated?", "law_mode": "off"}, headers=env["h_a"]
    ).json()
    assert body["answer_status"] == "withheld"
    assert reason in body["withheld_reason"]


def test_ask_keeps_statute_citations_separate_from_document_citations(env, monkeypatch):
    statute = "Every agreement in restraint of legal proceedings is void to that extent, subject to the exceptions."
    monkeypatch.setattr(doc_insights, "_statute_sources", lambda q, context="", k=3: [{
        "act": "Indian Contract Act", "year": "1872", "section": "28", "title": "Agreements in restraint of legal proceedings",
        "text": statute, "source_url": "https://example.test/ica", "source_warning": "",
    }])

    def qa(prompt):
        assert "[L1] STATUTE Indian Contract Act" in prompt
        doc_id = _source_id_for(prompt, "Governing Law")
        return {
            "answer": "The agreement chooses Indian law and Bengaluru courts; section 28 voids restraints on legal proceedings.",
            "document_citations": [
                {"source_id": doc_id, "quote": "governed by the laws of India and courts at Bengaluru"},
                {"source_id": "L1", "quote": statute[:60]},  # statute text labelled as a document quote
            ],
            "law_citations": [{"source_id": "L1", "quote": "Every agreement in restraint of legal proceedings is void"}],
        }

    monkeypatch.setattr(doc_insights, "_robust_ask", FakeLLM(qa=qa))
    body = env["client"].post(
        _url(env, "ask"),
        json={"question": "Is the governing law and jurisdiction clause valid under the Contract Act?", "law_mode": "auto"},
        headers=env["h_a"],
    ).json()
    assert body["answer_status"] == "grounded"
    assert body["law_consulted"] is True
    assert [c["clause_id"] for c in body["document_citations"]] == ["C7"]
    assert body["law_citations"][0]["act"] == "Indian Contract Act"
    assert "clause_id" not in body["law_citations"][0]
    assert "1 quotation(s) failed" in body["limitation"]


def test_statute_search_merges_rewritten_query_and_drops_distant_hits(monkeypatch):
    import app.rag.search as search_mod

    results = {
        "agreement in restraint of trade void Indian Contract Act": [
            {"text": "s27 text", "meta": {"act": "Indian Contract Act", "section": "27"}, "distance": 0.11},
        ],
        "Is the non-compete enforceable?": [
            {"text": "s393 text", "meta": {"act": "Companies Act", "section": "393"}, "distance": 0.29},
            {"text": "far text", "meta": {"act": "Companies Act", "section": "1"}, "distance": 0.7},
        ],
    }
    monkeypatch.setattr(doc_insights, "_law_queries", lambda q, ctx: ["agreement in restraint of trade void Indian Contract Act"])
    monkeypatch.setattr(search_mod, "search", lambda q, k=3, mode="dense": results[q])
    sources = doc_insights._statute_sources("Is the non-compete enforceable?", "Clause 4 – Non-Compete")
    assert [(s["act"], s["section"]) for s in sources] == [("Indian Contract Act", "27"), ("Companies Act", "393")]


def test_robust_ask_bypasses_empty_cached_reply(monkeypatch):
    monkeypatch.setattr(doc_insights, "cached_ask", lambda *a, **k: None)
    seen = {}

    def live(prompt, system="", max_tokens=0, **_):
        seen["max_tokens"] = max_tokens
        return '{"supported": true}'

    monkeypatch.setattr(doc_insights.llm, "ask", live)
    assert doc_insights._robust_ask("p", system="s", max_tokens=800) == '{"supported": true}'
    assert seen["max_tokens"] == 1200


def test_retrieval_prefers_relevant_clause(monkeypatch):
    monkeypatch.setattr(doc_insights, "_dense_ranking", lambda q, chunks: None)
    from app.core.parser import segment_clauses

    seg = segment_clauses(CONTRACT)
    chunks = doc_insights.document_chunks(seg["preamble"], seg["clauses"])
    top = doc_insights.retrieve_document_chunks("What are the monthly fees payable?", chunks, k=2)
    assert "C2" in {c["clause_id"] for c in top}
    assert doc_insights.needs_law("Is this enforceable under the Contract Act?", "auto")
    assert not doc_insights.needs_law("Who are the parties?", "auto")
