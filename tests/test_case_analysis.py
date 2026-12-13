"""Unit and workflow tests for the Case Analysis Agent."""

from __future__ import annotations

import json

from app.agents import case_analysis, doc_analysis
from app.agents.supervisor import run_document_workflow


def test_analyse_case_extracts_timeline_claims_and_evidence_gaps(monkeypatch) -> None:
    payload = {
        "forum": "NCLT Bengaluru Bench",
        "case_number": "CP (IB) No. 12/BB/2026",
        "parties": [
            {"name": "Acme Suppliers Pvt. Ltd.", "role": "Petitioner / Operational Creditor"},
            {"name": "Beta Manufacturing Ltd.", "role": "Respondent / Corporate Debtor"},
        ],
        "timeline": [
            {"date": "2026-01-10", "event": "Demand notice under IBC s.8 issued", "source_ref": "Para 4"},
            {"date": "2026-01-25", "event": "No reply or payment within 10 days", "source_ref": "Para 6"},
        ],
        "claims": [
            {
                "claim_id": "CL-1",
                "claimant": "Acme Suppliers Pvt. Ltd.",
                "summary": "Unpaid operational debt of INR 1.2 Crore",
                "relief_sought": "Initiation of CIRP under s.9 IBC",
                "legal_basis": "Insolvency and Bankruptcy Code, 2016 s.8, s.9",
            }
        ],
        "evidence_map": [
            {"item": "Invoice No. 104", "supports_claim": "CL-1", "status": "referenced", "source_ref": "Annexure A"},
            {"item": "Bank certificate under s.9(3)(c)", "supports_claim": "CL-1", "status": "missing_or_unverified", "source_ref": "Para 8"},
        ],
        "legal_issues": [
            {"issue": "Whether pre-existing dispute was raised prior to s.8 notice", "relevant_statutes": ["IBC 2016 s.8", "IBC 2016 s.9"]},
        ],
    }
    monkeypatch.setattr(case_analysis, "cached_ask", lambda *a, **kw: json.dumps(payload))

    res = case_analysis.analyse_case(
        [{"id": "C1", "heading": "Petition", "text": "NCLT petition under s.9 IBC..."}],
        document_title="NCLT Petition",
    )
    assert res["forum"] == "NCLT Bengaluru Bench"
    assert len(res["timeline"]) == 2
    assert len(res["claims"]) == 1
    types = {f["type"] for f in res["findings"]}
    assert "case_issue" in types
    assert "evidence_gap" in types


def test_supervisor_routes_case_analysis(monkeypatch) -> None:
    monkeypatch.setattr(
        doc_analysis,
        "analyse_metadata",
        lambda preamble, full_text: {"contract_type": "NCLT Petition", "parties": [], "governing_law": "India", "jurisdiction": "Bengaluru"},
    )
    monkeypatch.setattr(
        doc_analysis,
        "classify_clauses",
        lambda clauses: [{**c, "analysis": {"type": "other", "summary": "Fact", "obligations": [], "amounts": [], "periods": []}} for c in clauses],
    )
    monkeypatch.setattr(doc_analysis, "find_missing", lambda clauses, meta: [])
    monkeypatch.setattr(
        case_analysis,
        "cached_ask",
        lambda *a, **kw: json.dumps({
            "forum": "NCLT",
            "case_number": "CP-1/2026",
            "parties": [],
            "timeline": [{"date": "2026-01-01", "event": "Notice served", "source_ref": "C1"}],
            "claims": [],
            "evidence_map": [],
            "legal_issues": [{"issue": "Oppression under s.241 Companies Act", "relevant_statutes": ["Companies Act 2013 s.241"]}],
        }),
    )

    state = run_document_workflow(
        document_title="Case File",
        preamble="",
        clauses=[{"id": "C1", "heading": "Facts", "text": "Notice served on 2026-01-01."}],
        task="case_analysis",
    )
    assert state["steps"] == ["document_intelligence", "case_analysis", "evidence_validator", "report_generator"]
    assert "## Case Analysis Summary" in state["report_md"]
    assert len(state["findings"]) == 1
