"""Unit tests for Document Analysis hardening, obligations register, and Legal Drafting."""

from __future__ import annotations

import json

from app.agents import contractreview, doc_analysis, drafting


def test_find_inconsistencies_detects_cross_ref_date_and_party_variants() -> None:
    clauses = [
        {"id": "1", "heading": "1. Definitions", "text": "Acme Pvt. Ltd. enters this agreement with Beta Corp."},
        {"id": "2", "heading": "2. Payment", "text": "Acme Private Limited shall pay per Clause 99."},
    ]
    metadata = {
        "effective_date": "2026-01-01",
        "agreement_date": "2026-02-01",
        "parties": [{"name": "Acme Pvt. Ltd.", "role": "Buyer"}],
    }
    issues = doc_analysis.find_inconsistencies(clauses, metadata)
    types = {i["type"] for i in issues}
    assert "broken_cross_reference" in types
    assert "date_mismatch" in types
    assert "party_name_variant" in types


def test_extract_obligations_register_collects_structured_items() -> None:
    clauses = [
        {
            "id": "C2",
            "heading": "Payment",
            "text": "...",
            "analysis": {
                "type": "payment",
                "obligations": ["Buyer shall pay within 30 days"],
                "amounts": ["INR 5,00,000"],
                "periods": ["30 days"],
            },
        },
        {
            "id": "C3",
            "heading": "Boilerplate",
            "text": "...",
            "analysis": {"type": "other", "obligations": [], "amounts": [], "periods": []},
        },
    ]
    reg = contractreview.extract_obligations_register(clauses)
    assert len(reg) == 1
    assert reg[0]["clause_id"] == "C2"
    assert reg[0]["amounts"] == ["INR 5,00,000"]


def test_generate_document_draft_flags_unfilled_slots_and_exports_docx() -> None:
    templates = drafting.list_templates()
    assert any(t["template_id"] == "NDA-MUTUAL-01" for t in templates)

    partial = drafting.generate_document_draft(
        "NDA-MUTUAL-01",
        {"party_a_name": "Acme India Pvt. Ltd.", "governing_law": "Laws of India"},
    )
    assert "DRAFT: for lawyer review" in partial["draft_md"]
    assert partial["consistency_passed"] is False
    assert "party_b_name" in partial["unfilled_slots"]
    assert "[●: party_b_name]" in partial["draft_md"]

    docx_bytes = drafting.export_draft_docx("Mutual NDA", partial["draft_md"])
    assert docx_bytes[:2] == b"PK"  # valid ZIP/DOCX container


def test_draft_clause_redline_runs_bounded_recheck(monkeypatch) -> None:
    monkeypatch.setattr(
        drafting,
        "cached_ask",
        lambda *a, **kw: json.dumps({
            "proposed_clause": "Each Party shall indemnify the other for direct losses capped at 12 months' fees.",
            "reason": "Added a 12-month fee cap.",
        }),
    )
    monkeypatch.setattr(
        contractreview,
        "review_clause",
        lambda clause, user_party=None: {"has_issue": False},
    )

    res = drafting.draft_clause_redline(
        original_clause="Supplier shall indemnify Buyer without limit.",
        finding_issue="Uncapped indemnity",
        suggested_fix="Cap indemnity at 12 months' fees",
        finding_status="verified",
        clause_id="C9",
        clause_heading="Indemnity",
        clause_type="indemnity",
        user_party="Supplier",
    )
    assert res["status"] == "DRAFT: for lawyer review"
    assert res["recheck_rounds"] == 1
    assert res["recheck_passed"] is True
    assert "capped at 12 months" in res["proposed_clause"]
