"""LangGraph supervisor workflow for selective Document Intelligence, Contract Review, Validation, and Reporting."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph


class ReviewWorkflowState(TypedDict, total=False):
    document_title: str
    preamble: str
    clauses: list[dict[str, Any]]
    task: str  # "contract_review" | "compliance_check" | "full_review" | "case_analysis" | "metadata_only"
    user_party: str | None
    metadata: dict[str, Any]
    missing: list[str]
    inconsistencies: list[dict[str, Any]]
    obligations_register: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    risk_flags: list[dict[str, Any]]
    compliance_findings: list[dict[str, Any]]
    compliance_report: dict[str, Any]
    case_findings: list[dict[str, Any]]
    case_report: dict[str, Any]
    report_md: str
    steps: list[str]


def _doc_intel_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents import doc_analysis as d
    from app.agents.contractreview import extract_obligations_register

    clauses = [dict(c) for c in (state.get("clauses") or [])]
    preamble = state.get("preamble", "")
    full_text = "\n".join(c.get("text", "") for c in clauses)
    metadata = d.analyse_metadata(preamble, full_text)
    if clauses:
        clauses = d.classify_clauses(clauses)
    missing = d.find_missing(clauses, metadata) if clauses else []
    inconsistencies = d.find_inconsistencies(clauses, metadata) if clauses else []
    obligations_register = extract_obligations_register(clauses) if clauses else []
    steps = list(state.get("steps") or []) + ["document_intelligence"]
    return {
        "metadata": metadata,
        "clauses": clauses,
        "missing": missing,
        "inconsistencies": inconsistencies,
        "obligations_register": obligations_register,
        "steps": steps,
    }


def _route_after_doc_intel(state: ReviewWorkflowState) -> str:
    task = state.get("task") or "contract_review"
    if task == "metadata_only" or not state.get("clauses"):
        return "report_generator"
    if task == "compliance_check":
        return "compliance_check"
    if task == "case_analysis":
        return "case_analysis"
    return "risk_analysis"


def _route_after_contract_review(state: ReviewWorkflowState) -> str:
    if state.get("task") == "full_review":
        return "compliance_check"
    return "evidence_validator"


def _route_after_risk(state: ReviewWorkflowState) -> str:
    if any(flag.get("flagged") for flag in state.get("risk_flags") or []):
        return "legal_research"
    return _route_after_contract_review(state)


def _risk_analysis_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents import contractreview as cr

    clauses = state.get("clauses") or []
    flags = cr.triage_clauses(clauses, user_party=state.get("user_party"))
    by_id = {c["id"]: c for c in clauses}
    # Until research runs, every candidate clause is recorded as not researched.
    findings = [cr.skipped_finding(by_id[f["clause_id"]], f) for f in flags if not f.get("flagged")]
    findings += cr.missing_clause_findings(state.get("missing") or [])
    steps = list(state.get("steps") or []) + ["risk_analysis"]
    return {"risk_flags": flags, "findings": findings, "steps": steps}


def _legal_research_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents import contractreview as cr

    findings = cr.research_flagged(state.get("clauses") or [], state.get("risk_flags") or [],
                                   user_party=state.get("user_party"))
    findings += cr.missing_clause_findings(state.get("missing") or [])
    steps = list(state.get("steps") or []) + ["legal_research"]
    return {"findings": findings, "steps": steps}


def _compliance_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents.compliance import check_compliance

    clauses = state.get("clauses") or []
    full_text = "\n\n".join(c.get("text", "") for c in clauses)
    report = check_compliance(state.get("metadata") or {}, clauses, full_text)
    steps = list(state.get("steps") or []) + ["compliance_check"]
    return {
        "compliance_findings": report.get("findings") or [],
        "compliance_report": report,
        "steps": steps,
    }


def _case_analysis_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents.case_analysis import analyse_case

    clauses = state.get("clauses") or []
    full_text = "\n\n".join(c.get("text", "") for c in clauses)
    report = analyse_case(
        clauses,
        full_text,
        document_title=state.get("document_title") or "Case File",
    )
    steps = list(state.get("steps") or []) + ["case_analysis"]
    return {
        "case_findings": report.get("findings") or [],
        "case_report": report,
        "steps": steps,
    }


def _evidence_validator_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents.review_agent import review

    contract_findings = state.get("findings") or []
    validated = review(contract_findings, state.get("clauses") or []) if contract_findings else []
    compliance_findings = state.get("compliance_findings") or []
    case_findings = state.get("case_findings") or []
    steps = list(state.get("steps") or []) + ["evidence_validator"]
    return {"findings": validated + compliance_findings + case_findings, "steps": steps}


def _citation_verifier_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents.drafting import new_redraft_state
    from app.agents.review_agent import verify_citations_for_drafting

    findings = verify_citations_for_drafting(state.get("findings") or [], state.get("clauses") or [])
    for f in findings:
        if f.get("status") == "verified" and f.get("verified_citations"):
            f["redraft"] = new_redraft_state()
    steps = list(state.get("steps") or []) + ["citation_verifier"]
    return {"findings": findings, "steps": steps}


def _pending_redrafts(state: ReviewWorkflowState) -> list[dict[str, Any]]:
    return [f for f in state.get("findings") or [] if (f.get("redraft") or {}).get("outcome") == "pending"]


def _route_to_drafting(state: ReviewWorkflowState) -> str:
    return "drafting" if _pending_redrafts(state) else "report_generator"


def _drafting_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents.drafting import propose_redraft

    clause_text = {c["id"]: c.get("text", "") for c in state.get("clauses") or []}
    for f in _pending_redrafts(state):
        rd = f["redraft"]
        feedback = rd["critic_notes"][-1] if rd["previous_draft"] and rd["critic_notes"] else None
        rd["candidate"] = propose_redraft(
            original_clause=clause_text.get(f["clause_id"], ""),
            finding_issue=f.get("issue", ""),
            suggested_fix=f.get("suggested_fix", ""),
            verified_refs=[c["ref"] for c in f.get("verified_citations") or []],
            clause_id=f["clause_id"],
            clause_heading=f.get("clause_heading", ""),
            clause_type=f.get("type", ""),
            user_party=state.get("user_party"),
            previous_draft=rd["previous_draft"],
            critic_feedback=feedback,
            attempt=rd["critic_retries"] + 1,
        )
    steps = list(state.get("steps") or []) + ["drafting"]
    return {"findings": state.get("findings") or [], "steps": steps}


def _critic_node(state: ReviewWorkflowState) -> dict[str, Any]:
    from app.agents.drafting import NEEDS_HUMAN_REVIEW, apply_critic_verdict, critique_redraft

    for f in _pending_redrafts(state):
        rd = f["redraft"]
        verdict = critique_redraft(rd["candidate"]["proposed_clause"], clause_id=f["clause_id"],
                                   clause_heading=f.get("clause_heading", ""), clause_type=f.get("type", ""),
                                   user_party=state.get("user_party"))
        apply_critic_verdict(rd, verdict)
        if rd["outcome"] == NEEDS_HUMAN_REVIEW:
            f["evidence_status"] = f["status"]
            f["status"] = NEEDS_HUMAN_REVIEW
    steps = list(state.get("steps") or []) + ["critic"]
    return {"findings": state.get("findings") or [], "steps": steps}


def _report_generator_node(state: ReviewWorkflowState) -> dict[str, Any]:
    title = state.get("document_title") or "Document Review"
    metadata = state.get("metadata") or {}
    findings = state.get("findings") or []

    lines = [
        f"# Draft Legal Review Report: {title}",
        "",
        "> **Status:** Draft — requires qualified lawyer review and approval.",
        "",
        "## Document Metadata",
        f"- **Contract Type:** {metadata.get('contract_type') or 'Unknown'}",
        f"- **Governing Law:** {metadata.get('governing_law') or 'Not stated'}",
        f"- **Jurisdiction:** {metadata.get('jurisdiction') or 'Not stated'}",
        "",
        f"## Findings ({len(findings)})",
    ]
    if not findings:
        lines.append("No issues were flagged in this run.")
    case_rep = state.get("case_report") or {}
    if case_rep.get("timeline") or case_rep.get("claims"):
        lines.extend(["", "## Case Analysis Summary"])
        if case_rep.get("forum") or case_rep.get("case_number"):
            lines.append(f"- **Forum / Case No.:** {case_rep.get('forum') or 'N/A'} | {case_rep.get('case_number') or 'N/A'}")
        for ev in case_rep.get("timeline") or []:
            lines.append(f"- **{ev.get('date', 'Undated')}:** {ev.get('event', '')} ({ev.get('source_ref', '')})")
        lines.append("")
    for idx, f in enumerate(findings, start=1):
        cites = ", ".join(c.get("ref", "") for c in (f.get("citations") or []) if c.get("ref"))
        unverified = ", ".join(c.get("ref", "") for c in (f.get("unverified_citations") or []) if c.get("ref"))
        lines.extend([
            f"### {idx}. {f.get('issue') or 'Finding'} ({f.get('severity', 'medium')})",
            f"- **Clause:** {f.get('clause_id') or 'Missing clause'} — {f.get('clause_heading', '')}",
            f"- **Basis:** {f.get('basis', 'commercial')} | **Validation:** {f.get('status', 'pending')}",
            f"- **Explanation:** {f.get('explanation', '')}",
            f"- **Suggested Fix:** {f.get('suggested_fix', '')}",
            f"- **Citations:** {cites or 'None'}",
        ])
        if unverified:
            lines.append(f"- **Unverified references (quote not found in source; not relied on):** {unverified}")
        rd = f.get("redraft") or {}
        if rd.get("outcome") == "needs_human_review":
            lines.append(f"- **Redraft:** withheld. The critic rejected it after {rd.get('critic_retries', 0)} retries; "
                         "needs human review.")
        elif rd.get("proposed_clause"):
            label = "critic passed" if rd.get("outcome") == "accepted" else "no critic for this clause type"
            lines.append(f"- **Proposed redraft ({label}):** {rd['proposed_clause']}")
        lines.append("")
    steps = list(state.get("steps") or []) + ["report_generator"]
    return {"report_md": "\n".join(lines), "steps": steps}


def build_review_graph():
    graph = StateGraph(ReviewWorkflowState)
    graph.add_node("document_intelligence", _doc_intel_node)
    graph.add_node("risk_analysis", _risk_analysis_node)
    graph.add_node("legal_research", _legal_research_node)
    graph.add_node("compliance_check", _compliance_node)
    graph.add_node("case_analysis", _case_analysis_node)
    graph.add_node("evidence_validator", _evidence_validator_node)
    graph.add_node("citation_verifier", _citation_verifier_node)
    graph.add_node("drafting", _drafting_node)
    graph.add_node("critic", _critic_node)
    graph.add_node("report_generator", _report_generator_node)

    graph.add_edge(START, "document_intelligence")
    graph.add_conditional_edges(
        "document_intelligence",
        _route_after_doc_intel,
        {
            "risk_analysis": "risk_analysis",
            "compliance_check": "compliance_check",
            "case_analysis": "case_analysis",
            "report_generator": "report_generator",
        },
    )
    graph.add_conditional_edges(
        "risk_analysis",
        _route_after_risk,
        {
            "legal_research": "legal_research",
            "compliance_check": "compliance_check",
            "evidence_validator": "evidence_validator",
        },
    )
    graph.add_conditional_edges(
        "legal_research",
        _route_after_contract_review,
        {
            "compliance_check": "compliance_check",
            "evidence_validator": "evidence_validator",
        },
    )
    graph.add_edge("compliance_check", "evidence_validator")
    graph.add_edge("case_analysis", "evidence_validator")
    graph.add_conditional_edges(
        "evidence_validator",
        lambda s: "citation_verifier" if (s.get("task") or "contract_review") in {"contract_review", "full_review"}
        else "report_generator",
        {"citation_verifier": "citation_verifier", "report_generator": "report_generator"},
    )
    graph.add_conditional_edges(
        "citation_verifier", _route_to_drafting, {"drafting": "drafting", "report_generator": "report_generator"}
    )
    graph.add_edge("drafting", "critic")
    graph.add_conditional_edges(
        "critic", _route_to_drafting, {"drafting": "drafting", "report_generator": "report_generator"}
    )
    graph.add_edge("report_generator", END)
    return graph.compile()


_compiled_graph = build_review_graph()


def run_document_workflow(
    *,
    document_title: str,
    preamble: str,
    clauses: list[dict[str, Any]],
    task: str = "contract_review",
    user_party: str | None = None,
) -> ReviewWorkflowState:
    return _compiled_graph.invoke(
        {
            "document_title": document_title,
            "preamble": preamble,
            "clauses": clauses,
            "task": task,
            "user_party": user_party,
            "steps": [],
        }
    )
