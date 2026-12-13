"""Case Analysis Agent: builds timelines, party lists, claims, evidence maps, and legal issues."""

from __future__ import annotations

from typing import Any

from app.core.cache import cached_ask
from app.core.jsonutil import extract_json

SYSTEM = (
    "You are an Indian corporate litigation and dispute-resolution analyst assisting a qualified lawyer. "
    "Extract ONLY facts explicitly stated in the supplied case file, notice, or order. "
    "Never invent dates, case numbers, parties, or evidence. If something is missing, use null or empty lists. "
    "Reply with JSON only."
)


def analyse_case(
    clauses: list[dict[str, Any]],
    full_text: str = "",
    *,
    document_title: str = "Case File",
) -> dict[str, Any]:
    """Extract structured parties, chronological timeline, claims, evidence map, and legal issues."""
    text = full_text or "\n\n".join(
        f"[{c.get('id', 'C')}] {c.get('heading', '')}\n{c.get('text', '')}"
        for c in clauses
    )
    if not text.strip():
        return {
            "document_title": document_title,
            "forum": None,
            "case_number": None,
            "parties": [],
            "timeline": [],
            "claims": [],
            "evidence_map": [],
            "legal_issues": [],
            "findings": [],
        }

    prompt = f"""Analyse this Indian corporate dispute / case file / legal notice.

DOCUMENT ({document_title}):
{text[:10000]}

Return JSON with this exact structure:
{{
  "forum": str|null,
  "case_number": str|null,
  "parties": [{{"name": str, "role": str}}],
  "timeline": [{{"date": str, "event": str, "source_ref": str}}],
  "claims": [{{"claim_id": str, "claimant": str, "summary": str, "relief_sought": str, "legal_basis": str}}],
  "evidence_map": [{{"item": str, "supports_claim": str, "status": "referenced"|"missing_or_unverified", "source_ref": str}}],
  "legal_issues": [{{"issue": str, "relevant_statutes": [str]}}]
}}"""

    raw = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=2500))
    if not isinstance(raw, dict):
        raw = {}

    parties = [p for p in (raw.get("parties") or []) if isinstance(p, dict)]
    timeline = [t for t in (raw.get("timeline") or []) if isinstance(t, dict)]
    claims = [c for c in (raw.get("claims") or []) if isinstance(c, dict)]
    evidence_map = [e for e in (raw.get("evidence_map") or []) if isinstance(e, dict)]
    legal_issues = [i for i in (raw.get("legal_issues") or []) if isinstance(i, dict)]

    findings: list[dict[str, Any]] = []
    for idx, issue in enumerate(legal_issues, start=1):
        statutes = ", ".join(str(s) for s in (issue.get("relevant_statutes") or []) if s)
        findings.append({
            "clause_id": None,
            "clause_heading": f"Case Issue #{idx}",
            "type": "case_issue",
            "basis": "statutory" if statutes else "factual",
            "severity": "medium",
            "issue": str(issue.get("issue") or f"Legal Issue {idx}"),
            "explanation": f"Relevant authorities cited/implicated: {statutes or 'None stated in document'}.",
            "suggested_fix": "Verify cited authorities and supporting evidence before drafting/filing.",
            "evidence": {"timeline_count": len(timeline), "evidence_count": len(evidence_map)},
            "citations": [{"ref": s, "act": s, "section": ""} for s in (issue.get("relevant_statutes") or []) if s],
            "status": "pending",
        })

    for ev in evidence_map:
        if ev.get("status") == "missing_or_unverified":
            findings.append({
                "clause_id": None,
                "clause_heading": "Evidence Gap",
                "type": "evidence_gap",
                "basis": "factual",
                "severity": "high",
                "issue": f"Unverified/missing evidence: {ev.get('item', 'Document')}",
                "explanation": f"Supports claim {ev.get('supports_claim', 'unspecified')} (ref: {ev.get('source_ref', 'N/A')}).",
                "suggested_fix": "Obtain and attach the primary document or certified copy.",
                "evidence": ev,
                "citations": [],
                "status": "pending",
            })

    return {
        "document_title": document_title,
        "forum": raw.get("forum"),
        "case_number": raw.get("case_number"),
        "parties": parties,
        "timeline": timeline,
        "claims": claims,
        "evidence_map": evidence_map,
        "legal_issues": legal_issues,
        "findings": findings,
    }
