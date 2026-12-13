"""Unit and workflow tests for the Indian corporate-law Compliance Agent."""

from __future__ import annotations

import json

from app.agents import compliance, doc_analysis, contractreview, review_agent
from app.agents.supervisor import run_document_workflow


def test_compliance_rule_library_has_all_six_categories() -> None:
    rules = compliance.load_rules()
    assert len(rules) >= 15
    categories = {r.get("category") for r in rules}
    assert {
        "Authority and approvals",
        "Related-party and director dealings",
        "Cross-border",
        "Execution formalities",
        "Data protection",
        "Contract policy",
    }.issubset(categories)


def test_evaluate_applicability_handles_missing_facts_as_cannot_determine() -> None:
    facts = {"has_company_party": True, "governing_law_india": None}
    assert compliance.evaluate_applicability(
        {"all": [{"fact": "has_company_party", "eq": True}]}, facts
    ) == "applicable"
    assert compliance.evaluate_applicability(
        {"all": [{"fact": "has_company_party", "eq": False}]}, facts
    ) == "not_applicable"
    assert compliance.evaluate_applicability(
        {"all": [{"fact": "has_company_party", "eq": True}, {"fact": "governing_law_india", "eq": True}]},
        facts,
    ) == "cannot_determine"


def test_check_compliance_screens_indian_corporate_agreement(monkeypatch) -> None:
    sample_text = (
        "This Services Agreement is entered into on 15 January 2026 between "
        "Acme India Pvt. Ltd. (CIN: U72900KA2020PTC000001) and Global Corp Inc., "
        "a Delaware corporation, for fees of INR 25,00,000. "
        "The Supplier shall process personal data of Indian users. "
        "This Agreement shall be governed by the laws of India with exclusive jurisdiction in Bengaluru."
    )

    def fake_ask(prompt: str, system: str = "", max_tokens: int = 2500) -> str:
        return json.dumps([
            {
                "rule_id": "CORP-AUTH-01",
                "status": "non_compliant",
                "evidence_quote": "",
                "explanation": "No signatory designation or board authority is stated.",
            },
            {
                "rule_id": "CORP-DPDP-01",
                "status": "non_compliant",
                "evidence_quote": "process personal data of Indian users",
                "explanation": "Personal data is processed but no DPDP Act roles or DPA obligations appear.",
            },
        ])

    monkeypatch.setattr(compliance, "cached_ask", fake_ask)
    report = compliance.check_compliance(
        metadata={
            "contract_type": "Services Agreement",
            "parties": [{"name": "Acme India Pvt. Ltd.", "role": "Client"}],
            "effective_date": "15 January 2026",
            "governing_law": "Laws of India",
        },
        clauses=[{"id": "C1", "heading": "Scope", "text": sample_text}],
        full_text=sample_text,
    )

    by_id = {r["rule_id"]: r for r in report["results"]}
    assert by_id["CORP-EXEC-01"]["status"] == "compliant"
    assert by_id["CORP-POL-01"]["status"] == "compliant"
    assert by_id["CORP-RPT-01"]["status"] == "not_applicable"
    assert by_id["CORP-DPDP-01"]["status"] == "non_compliant"
    assert by_id["CORP-XB-01"]["status"] == "cannot_determine"  # not returned by fake model -> safe fallback
    assert any(f["evidence"]["rule_id"] == "CORP-DPDP-01" for f in report["findings"])


def test_supervisor_runs_full_review_with_compliance(monkeypatch) -> None:
    monkeypatch.setattr(
        doc_analysis,
        "analyse_metadata",
        lambda preamble, full_text: {
            "contract_type": "Vendor Agreement",
            "parties": [{"name": "Beta Pvt. Ltd.", "role": "Buyer"}],
            "governing_law": "India",
            "jurisdiction": "Mumbai",
        },
    )
    monkeypatch.setattr(
        doc_analysis,
        "classify_clauses",
        lambda clauses: [
            {**c, "analysis": {"type": "other", "summary": "General", "obligations": [], "amounts": [], "periods": []}}
            for c in clauses
        ],
    )
    monkeypatch.setattr(doc_analysis, "find_missing", lambda clauses, meta: [])
    monkeypatch.setattr(contractreview, "review_contract", lambda clauses, missing: [])
    monkeypatch.setattr(review_agent, "review", lambda findings, clauses: findings)
    monkeypatch.setattr(compliance, "cached_ask", lambda *a, **kw: "[]")

    state = run_document_workflow(
        document_title="Vendor Agreement",
        preamble="",
        clauses=[{"id": "C1", "heading": "General", "text": "Beta Pvt. Ltd. agrees to pay INR 1,00,000."}],
        task="full_review",
    )
    assert state["steps"] == [
        "document_intelligence",
        "risk_analysis",
        "compliance_check",
        "evidence_validator",
        "citation_verifier",
        "report_generator",
    ]
    assert len(state["findings"]) >= 1
