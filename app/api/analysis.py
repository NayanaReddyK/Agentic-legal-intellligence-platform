"""Document analysis, finding review, and report approval routes."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.supervisor import run_document_workflow
from app.auth.deps import get_current_user, record_audit, require_matter_access
from app.db.models import AgentRun, Document, Finding, Report, Review, User
from app.db.session import get_db

router = APIRouter(tags=["analysis"])


class AnalyzeRequest(BaseModel):
    task: str = Field(
        default="contract_review",
        pattern="^(contract_review|compliance_check|full_review|case_analysis|metadata_only)$",
    )
    user_party: str | None = Field(default=None, max_length=120)
    redact_pii: bool = Field(default=False)


class ReviewFindingRequest(BaseModel):
    decision: str = Field(pattern="^(accepted|rejected|edited)$")
    edited_fix: str = Field(default="", max_length=4000)
    comment: str = Field(default="", max_length=2000)


class ApproveReportRequest(BaseModel):
    content_md: str | None = Field(default=None, max_length=50000)
    comment: str = Field(default="", max_length=2000)


def _serialize_finding(f: Finding) -> dict:
    return {
        "id": f.id,
        "matter_id": f.matter_id,
        "document_id": f.document_id,
        "clause_id": f.clause_id,
        "clause_heading": f.clause_heading,
        "finding_type": f.finding_type,
        "basis": f.basis,
        "severity": f.severity,
        "issue": f.issue,
        "explanation": f.explanation,
        "suggested_fix": f.suggested_fix,
        "citations": f.citations_json,
        "evidence": f.evidence_json,
        "status": f.status,
        "validation_status": f.validation_status,
        "needs_human_review": f.validation_status == "needs_human_review",
        "redraft": f.redraft_json,
        "version": f.version,
        "created_at": f.created_at.isoformat(),
    }


def _public_redraft(rd: dict | None) -> dict | None:
    if not rd or rd.get("outcome") == "pending":
        return None
    return {k: rd.get(k) for k in ("outcome", "proposed_clause", "reason", "critic_rounds", "critic_retries", "critic_notes")}


def _serialize_report(r: Report) -> dict:
    return {
        "id": r.id,
        "matter_id": r.matter_id,
        "document_id": r.document_id,
        "version": r.version,
        "title": r.title,
        "content_md": r.content_md,
        "status": r.status,
        "kind": r.kind,
        "approved_by": r.approved_by,
        "approved_at": r.approved_at.isoformat() if r.approved_at else None,
        "created_at": r.created_at.isoformat(),
    }


@router.post("/documents/{document_id}/analyze")
def analyze_document(
    document_id: int,
    payload: AnalyzeRequest = AnalyzeRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    require_matter_access(doc.matter_id, user, db, min_permission="editor")

    meta = doc.metadata_json or {}
    if doc.status == "needs_ocr" or meta.get("ocr_required"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Document has no extractable text layer; OCR is required before analysis.",
        )

    run = AgentRun(
        matter_id=doc.matter_id,
        document_id=doc.id,
        task=payload.task,
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        preamble = meta.get("preamble", "")
        clauses = meta.get("clauses", [])
        if payload.redact_pii:
            from app.core.redact import redact_clauses, redact_text

            preamble, _ = redact_text(preamble)
            clauses, _ = redact_clauses(clauses)
        state = run_document_workflow(
            document_title=doc.title,
            preamble=preamble,
            clauses=clauses,
            task=payload.task,
            user_party=payload.user_party,
        )
    except Exception as exc:
        run.status = "failed"
        run.error = str(exc)[:1000]
        run.finished_at = datetime.now(timezone.utc)
        db.add(run)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Analysis workflow failed: {exc}",
        ) from exc

    doc.metadata_json = {
        **meta,
        "contract_metadata": state.get("metadata") or {},
        "classified_clauses": state.get("clauses") or [],
    }
    doc.status = "analyzed"
    db.add(doc)

    saved_findings: list[Finding] = []
    for raw in state.get("findings") or []:
        f = Finding(
            matter_id=doc.matter_id,
            document_id=doc.id,
            clause_id=raw.get("clause_id"),
            clause_heading=str(raw.get("clause_heading") or ""),
            finding_type=str(raw.get("type") or "general"),
            basis=str(raw.get("basis") or "commercial"),
            severity=str(raw.get("severity") or "medium"),
            issue=str(raw.get("issue") or "Flagged issue"),
            explanation=str(raw.get("explanation") or ""),
            suggested_fix=str(raw.get("suggested_fix") or ""),
            evidence_json=raw.get("evidence") or {},
            citations_json=raw.get("citations") or [],
            status="pending",
            validation_status=str(raw.get("status") or ""),
            redraft_json=_public_redraft(raw.get("redraft")),
            version=1,
        )
        db.add(f)
        saved_findings.append(f)

    report_version = (
        db.query(Report)
        .filter(Report.matter_id == doc.matter_id, Report.document_id == doc.id)
        .count()
        + 1
    )
    report = Report(
        matter_id=doc.matter_id,
        document_id=doc.id,
        version=report_version,
        title=f"Review Report: {doc.title}",
        content_md=state.get("report_md") or "",
        status="draft",
        created_by=user.id,
    )
    db.add(report)

    run.status = "completed"
    run.finished_at = datetime.now(timezone.utc)
    run.state_json = {
        "steps": state.get("steps") or [],
        "clause_count": len(state.get("clauses") or []),
        "finding_count": len(saved_findings),
        "research_skipped": sum(1 for raw in state.get("findings") or [] if raw.get("research_skipped")),
        "needs_human_review": sum(1 for f in saved_findings if f.validation_status == "needs_human_review"),
    }
    db.add(run)
    db.commit()
    for f in saved_findings:
        db.refresh(f)
    db.refresh(report)

    record_audit(
        db,
        user_id=user.id,
        matter_id=doc.matter_id,
        action="document.analyzed",
        resource_type="document",
        resource_id=doc.id,
        detail={"run_id": run.id, "task": payload.task, "finding_count": len(saved_findings)},
    )
    return {
        "run_id": run.id,
        "steps": state.get("steps") or [],
        "metadata": state.get("metadata") or {},
        "findings": [_serialize_finding(f) for f in saved_findings],
        "report": _serialize_report(report),
    }


@router.get("/analysis/{run_id}")
def get_analysis_run(
    run_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis run not found.")
    require_matter_access(run.matter_id, user, db, min_permission="viewer")
    return {
        "id": run.id,
        "matter_id": run.matter_id,
        "document_id": run.document_id,
        "task": run.task,
        "status": run.status,
        "state": run.state_json,
        "error": run.error,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


@router.get("/matters/{matter_id}/findings")
def list_matter_findings(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_matter_access(matter_id, user, db, min_permission="viewer")
    rows = (
        db.query(Finding)
        .filter(Finding.matter_id == matter_id)
        .order_by(Finding.id.desc())
        .all()
    )
    return [_serialize_finding(f) for f in rows]


@router.post("/findings/{finding_id}/review")
def review_finding(
    finding_id: int,
    payload: ReviewFindingRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if user.role not in {"lawyer", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only lawyers or admins can review findings.",
        )
    finding = db.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found.")
    require_matter_access(finding.matter_id, user, db, min_permission="editor")

    finding.status = payload.decision
    if payload.decision == "edited" and payload.edited_fix.strip():
        finding.suggested_fix = payload.edited_fix.strip()
        finding.version += 1
    db.add(finding)
    db.add(
        Review(
            finding_id=finding.id,
            reviewer_id=user.id,
            decision=payload.decision,
            edited_fix=payload.edited_fix.strip(),
            comment=payload.comment.strip(),
        )
    )
    db.commit()
    db.refresh(finding)

    record_audit(
        db,
        user_id=user.id,
        matter_id=finding.matter_id,
        action="finding.reviewed",
        resource_type="finding",
        resource_id=finding.id,
        detail={"decision": payload.decision},
    )
    return _serialize_finding(finding)


@router.get("/matters/{matter_id}/reports")
def list_matter_reports(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_matter_access(matter_id, user, db, min_permission="viewer")
    rows = (
        db.query(Report)
        .filter(Report.matter_id == matter_id)
        .order_by(Report.id.desc())
        .all()
    )
    return [_serialize_report(r) for r in rows]


@router.post("/reports/{report_id}/approve")
def approve_report(
    report_id: int,
    payload: ApproveReportRequest = ApproveReportRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if user.role not in {"lawyer", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only lawyers or admins can approve reports.",
        )
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    require_matter_access(report.matter_id, user, db, min_permission="editor")

    if payload.content_md is not None:
        report.content_md = payload.content_md
    report.status = "approved"
    report.approved_by = user.id
    report.approved_at = datetime.now(timezone.utc)
    db.add(report)
    db.add(
        Review(
            report_id=report.id,
            reviewer_id=user.id,
            decision="approved",
            comment=payload.comment.strip(),
        )
    )
    db.commit()
    db.refresh(report)

    record_audit(
        db,
        user_id=user.id,
        matter_id=report.matter_id,
        action="report.approved",
        resource_type="report",
        resource_id=report.id,
        detail={"version": report.version},
    )
    return _serialize_report(report)


class DraftGenerateRequest(BaseModel):
    template_id: str = Field(min_length=3, max_length=64)
    slots: dict[str, str] = Field(default_factory=dict)
    position: str = Field(default="preferred", pattern="^(preferred|fallback)$")
    include_optional: list[str] = Field(default_factory=list)


class DraftRedlineRequest(BaseModel):
    finding_id: int
    original_clause: str = Field(min_length=5, max_length=8000)
    finding_issue: str = Field(min_length=3, max_length=500)
    suggested_fix: str = Field(default="", max_length=2000)
    clause_id: str = Field(default="C1", max_length=32)
    clause_heading: str = Field(default="Clause", max_length=200)
    clause_type: str = Field(default="", max_length=64)
    position: str = Field(default="preferred", pattern="^(preferred|fallback)$")
    user_party: str | None = Field(default=None, max_length=120)


@router.get("/drafting/templates")
def get_drafting_templates(user: User = Depends(get_current_user)) -> list[dict]:
    from app.agents.drafting import list_templates

    return list_templates()


@router.post("/drafting/generate")
def generate_draft_endpoint(
    payload: DraftGenerateRequest,
    user: User = Depends(get_current_user),
) -> dict:
    from app.agents.drafting import generate_document_draft

    try:
        return generate_document_draft(
            payload.template_id,
            payload.slots,
            position=payload.position,
            include_optional=payload.include_optional,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


class DraftExportRequest(BaseModel):
    title: str = Field(default="Legal Draft", min_length=1, max_length=200)
    draft_md: str = Field(min_length=5, max_length=100000)


@router.post("/drafting/export")
def export_draft_endpoint(
    payload: DraftExportRequest,
    user: User = Depends(get_current_user),
) -> Response:
    from app.agents.drafting import export_draft_docx

    docx_bytes = export_draft_docx(payload.title, payload.draft_md)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in payload.title)[:60] or "draft"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_DRAFT.docx"'},
    )


@router.post("/drafting/redline")
def redline_clause_endpoint(
    payload: DraftRedlineRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    from app.agents.drafting import RedlineRefused, draft_clause_redline

    finding = db.get(Finding, payload.finding_id)
    if finding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found.")
    require_matter_access(finding.matter_id, user, db, min_permission="editor")

    try:
        return draft_clause_redline(
            original_clause=payload.original_clause,
            finding_issue=payload.finding_issue,
            suggested_fix=payload.suggested_fix,
            finding_status=finding.validation_status,
            citations=finding.citations_json or [],
            clause_id=payload.clause_id,
            clause_heading=payload.clause_heading,
            clause_type=payload.clause_type,
            position=payload.position,
            user_party=payload.user_party,
        )
    except RedlineRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
