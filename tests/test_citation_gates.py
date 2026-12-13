"""Tests that unverified citations are withheld from answers, reports, and clause redrafts."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, inspect, text

from app.agents import drafting, legal_research, review_agent

SOURCE_TEXT = (
    "Every listed public company shall constitute an Audit Committee consisting of "
    "a minimum of three directors with independent directors forming a majority."
)
GOOD_QUOTE = "shall constitute an Audit Committee consisting of a minimum of three directors"


@pytest.fixture()
def research_env(monkeypatch):
    hits = [{
        "text": SOURCE_TEXT,
        "distance": 0.2,
        "meta": {"act": "Companies Act", "year": 2013, "section": "177", "title": "Audit Committee"},
    }]
    monkeypatch.setattr(legal_research, "search", lambda q, k=5, mode="dense": list(hits))
    monkeypatch.setattr(legal_research, "search_mca_history", lambda q, k=2: [])
    monkeypatch.setattr(legal_research.vaquill_client, "is_configured", lambda: False)

    def install(answer_json: dict, support):
        def fake_ask(prompt, system="", **kw):
            if system.startswith("Strict legal verifier"):
                if isinstance(support, Exception):
                    raise support
                return json.dumps(support)
            return json.dumps(answer_json)

        monkeypatch.setattr(legal_research, "cached_ask", fake_ask)

    return install


MODEL_ANSWER = "Listed companies must have an Audit Committee of at least three directors."


def _gate_step(res: dict) -> dict:
    return next(s for s in res["workflow"] if s["name"] == "Release answer")


def test_research_releases_answer_only_when_quote_and_support_pass(research_env) -> None:
    research_env(
        {"answer": MODEL_ANSWER, "citations": [{"source_id": "S1", "quote": GOOD_QUOTE}], "limitation": ""},
        {"supported": True, "note": ""},
    )
    res = legal_research.answer_legal_question("When is an audit committee required?")
    assert res["answer_status"] == "grounded"
    assert res["answer"] == MODEL_ANSWER
    assert res["abstained"] is False
    assert res["citations"][0]["quote_verified"] is True
    assert _gate_step(res)["status"] == "complete"


def test_research_withholds_answer_when_no_quote_survives(research_env) -> None:
    research_env(
        {"answer": MODEL_ANSWER, "citations": [{"source_id": "S1", "quote": "a quote that is not in the source text at all"}]},
        {"supported": True, "note": ""},
    )
    res = legal_research.answer_legal_question("When is an audit committee required?")
    assert res["answer_status"] == "withheld"
    assert res["abstained"] is True
    assert res["citations"] == []
    assert MODEL_ANSWER not in res["answer"]
    assert "Answer withheld" in res["answer"]
    assert "matched the retrieved source text" in res["withheld_reason"]
    assert _gate_step(res)["status"] == "attention"


def test_research_withholds_answer_when_support_check_fails(research_env) -> None:
    research_env(
        {"answer": MODEL_ANSWER, "citations": [{"source_id": "S1", "quote": GOOD_QUOTE}]},
        {"supported": False, "note": "Adds a majority-independence claim not in the passage."},
    )
    res = legal_research.answer_legal_question("When is an audit committee required?")
    assert res["answer_status"] == "withheld"
    assert MODEL_ANSWER not in res["answer"]
    assert "semantic support check" in res["withheld_reason"].lower()


@pytest.mark.parametrize("verifier_output", [RuntimeError("LLM down"), {"note": "no boolean"}])
def test_research_verifier_error_is_not_counted_as_supported(research_env, verifier_output) -> None:
    research_env(
        {"answer": MODEL_ANSWER, "citations": [{"source_id": "S1", "quote": GOOD_QUOTE}]},
        verifier_output,
    )
    res = legal_research.answer_legal_question("When is an audit committee required?")
    assert res["answer_status"] == "withheld"
    assert MODEL_ANSWER not in res["answer"]
    assert "could not be completed" in res["withheld_reason"]


def _finding(quote: str) -> dict:
    return {
        "clause_id": "C2",
        "clause_heading": "Indemnity",
        "type": "indemnity",
        "has_issue": True,
        "basis": "statutory",
        "severity": "high",
        "confidence": "high",
        "issue": "Uncapped indemnity",
        "explanation": "No cap.",
        "suggested_fix": "Add a cap.",
        "supporting_quote": quote,
        "evidence": {
            "Indian Contract Act s.124": "A contract by which one party promises to save the other from loss caused to him by the conduct of the promisor himself",
            "Indian Contract Act s.73": "When a contract has been broken, the party who suffers by such breach is entitled to receive compensation",
        },
        "citations": [
            {"act": "Indian Contract Act", "section": "124", "ref": "Indian Contract Act s.124"},
            {"act": "Indian Contract Act", "section": "73", "ref": "Indian Contract Act s.73"},
        ],
        "retrieved": ["Indian Contract Act s.124", "Indian Contract Act s.73"],
    }


def _review(monkeypatch, finding: dict, verdict: str = "supports") -> dict:
    monkeypatch.setattr(
        review_agent,
        "_check_applicability",
        lambda todo, clause_text: {
            0: {
                "claim_matches_clause": True,
                "overstated": False,
                "citations": [{"ref": c["ref"], "verdict": verdict} for c in finding["citations"]],
            }
        },
    )
    return review_agent.review([finding], [{"id": "C2", "text": "Vendor indemnifies Client without limit."}])[0]


def test_contract_review_keeps_only_quote_verified_citations(monkeypatch) -> None:
    f = _review(monkeypatch, _finding("one party promises to save the other from loss"))
    assert f["status"] == "verified"
    assert [c["ref"] for c in f["citations"]] == ["Indian Contract Act s.124"]
    assert [c["ref"] for c in f["unverified_citations"]] == ["Indian Contract Act s.73"]

    md = review_agent.render_markdown(review_agent.build_report({"contract_type": "MSA"}, [f]))
    assert "**Sources:** Indian Contract Act s.124" in md
    assert "Unverified references (quote not found in source; not relied on):** Indian Contract Act s.73" in md


def test_contract_review_failed_quote_is_not_shown_as_law(monkeypatch) -> None:
    f = _review(monkeypatch, _finding("indemnity must always be capped by statute"))
    assert f["quote_verified"] is False
    assert f["status"] != "verified"
    assert f["citations"] == []
    assert len(f["unverified_citations"]) == 2

    md = review_agent.render_markdown(review_agent.build_report({"contract_type": "MSA"}, [f]))
    assert "**Sources:**" not in md
    assert "not relied on" in md


def test_supervisor_report_labels_unverified_references() -> None:
    from app.agents.supervisor import _report_generator_node

    out = _report_generator_node({
        "document_title": "MSA",
        "findings": [{
            "issue": "Uncapped indemnity",
            "status": "needs_review",
            "citations": [],
            "unverified_citations": [{"ref": "Indian Contract Act s.73"}],
        }],
    })
    assert "**Citations:** None" in out["report_md"]
    assert "not relied on):** Indian Contract Act s.73" in out["report_md"]


@pytest.mark.parametrize("status", ["needs_review", "commercial_risk", "disputed", "unchecked", "rule_based", "pending", ""])
def test_redline_refused_unless_finding_verified(monkeypatch, status) -> None:
    def no_llm(*a, **kw):
        raise AssertionError("The drafting model must not be called for an unverified finding.")

    monkeypatch.setattr(drafting, "cached_ask", no_llm)
    with pytest.raises(drafting.RedlineRefused, match="Redraft refused"):
        drafting.draft_clause_redline(
            original_clause="Supplier shall indemnify Buyer without limit.",
            finding_issue="Uncapped indemnity",
            suggested_fix="Cap it.",
            finding_status=status,
        )


def test_redline_prompt_uses_only_supporting_citations(monkeypatch) -> None:
    prompts: list[str] = []

    def fake_ask(prompt, **kw):
        prompts.append(prompt)
        return json.dumps({"proposed_clause": "Capped indemnity.", "reason": "Cap added."})

    monkeypatch.setattr(drafting, "cached_ask", fake_ask)
    res = drafting.draft_clause_redline(
        original_clause="Supplier shall indemnify Buyer without limit.",
        finding_issue="Uncapped indemnity",
        suggested_fix="Cap it.",
        finding_status="verified",
        citations=[
            {"ref": "Indian Contract Act s.124", "verdict": "supports"},
            {"ref": "Indian Contract Act s.73", "verdict": "related"},
        ],
    )
    assert res["proposed_clause"] == "Capped indemnity."
    assert "Verified legal basis: Indian Contract Act s.124" in prompts[0]
    assert "s.73" not in prompts[0]


def test_init_db_adds_validation_status_to_existing_findings_table(tmp_path) -> None:
    from app.db.session import init_db

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}", future=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE findings (id INTEGER PRIMARY KEY, issue VARCHAR(512) NOT NULL)"))
        conn.execute(text("INSERT INTO findings (id, issue) VALUES (1, 'Old finding')"))
    init_db(engine)
    init_db(engine)
    assert "validation_status" in {c["name"] for c in inspect(engine).get_columns("findings")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT validation_status FROM findings WHERE id = 1")).scalar() == ""
