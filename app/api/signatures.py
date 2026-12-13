"""Save generated drafts to a matter and send lawyer-approved drafts for DocuSign e-signature."""

from __future__ import annotations

import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.analysis import _serialize_report
from app.auth.deps import get_current_user, record_audit, require_matter_access
from app.core import docusign
from app.db.models import Report, SignatureEnvelope, User
from app.db.session import get_db

router = APIRouter(tags=["signatures"])

SIGNATURE_SPACE_PT = 54


class SaveDraftRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content_md: str = Field(min_length=5, max_length=100000)


class Signer(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SendForSignatureRequest(BaseModel):
    signers: list[Signer] = Field(min_length=1, max_length=10)
    email_subject: str = Field(default="", max_length=100)


def _utc_iso(value: datetime | None) -> str | None:
    # SQLite drops tzinfo; stored values are UTC, so mark them as such for the browser.
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _serialize_envelope(e: SignatureEnvelope) -> dict:
    return {
        "id": e.id,
        "matter_id": e.matter_id,
        "report_id": e.report_id,
        "envelope_id": e.envelope_id,
        "status": e.status,
        "signers": e.signers_json,
        "sent_by": e.sent_by,
        "sent_at": _utc_iso(e.sent_at),
        "status_checked_at": _utc_iso(e.status_checked_at),
        "completed_at": _utc_iso(e.completed_at),
    }


def build_signing_docx(report: Report, signers: list[dict[str, str]], approver_name: str) -> bytes:
    """Approved draft as DOCX (keeping its lawyer-review notice) plus a signature block with DocuSign anchors."""
    from docx import Document
    from docx.shared import Pt, RGBColor

    from app.agents.drafting import export_draft_docx

    def white_anchor(para, text: str) -> None:
        para.add_run(text).font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    doc = Document(io.BytesIO(export_draft_docx(report.title, report.content_md)))
    approved_on = report.approved_at.date().isoformat() if report.approved_at else ""
    doc.add_paragraph(f"Approved for signature by {approver_name} on {approved_on}.")
    doc.add_heading("Electronic signatures", level=2)
    for i, s in enumerate(signers, start=1):
        name = doc.add_paragraph(f"{s['name']} <{s['email']}>")
        name.paragraph_format.space_after = Pt(0)
        name.paragraph_format.keep_with_next = True
        # The signed DocuSign stamp is ~50pt tall and sits above the /sn/ anchor (see
        # SIGN_HERE_ANCHOR_Y_OFFSET), so the signature line needs that much clear space above it.
        line = doc.add_paragraph("Signature: ")
        line.paragraph_format.space_before = Pt(SIGNATURE_SPACE_PT)
        line.paragraph_format.space_after = Pt(8)
        line.paragraph_format.keep_with_next = True
        white_anchor(line, f"/sn{i}/")
        line.add_run("_" * 36)
        date = doc.add_paragraph("Date: ")
        date.paragraph_format.space_after = Pt(18)
        white_anchor(date, f"/ds{i}/")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@router.get("/esign/status")
def esign_status(user: User = Depends(get_current_user)) -> dict:
    config = docusign.load_config()
    return {
        "configured": config is not None,
        "base_path": config.base_path if config else None,
    }


@router.post("/matters/{matter_id}/drafts")
def save_draft_to_matter(
    matter_id: int,
    payload: SaveDraftRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_matter_access(matter_id, user, db, min_permission="editor")
    version = db.query(Report).filter(Report.matter_id == matter_id, Report.kind == "draft").count() + 1
    report = Report(
        matter_id=matter_id,
        version=version,
        title=payload.title.strip(),
        content_md=payload.content_md,
        status="draft",
        kind="draft",
        created_by=user.id,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    record_audit(
        db,
        user_id=user.id,
        matter_id=matter_id,
        action="draft.saved",
        resource_type="report",
        resource_id=report.id,
        detail={"version": report.version},
    )
    return _serialize_report(report)


@router.post("/reports/{report_id}/signature")
def send_for_signature(
    report_id: int,
    payload: SendForSignatureRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    require_matter_access(report.matter_id, user, db, min_permission="editor")
    if report.kind != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only generated drafts saved to the matter can be sent for signature.",
        )
    if report.status != "approved" or report.approved_by is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This draft has not been approved by a lawyer and cannot be sent for signature.",
        )
    try:
        client = docusign.get_client()
    except docusign.DocuSignNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    signers = [{"name": s.name.strip(), "email": s.email.strip()} for s in payload.signers]
    approver = db.get(User, report.approved_by)
    docx_bytes = build_signing_docx(report, signers, approver.name if approver else f"user #{report.approved_by}")
    safe_name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in report.title)[:60] or "draft"
    try:
        sent = client.create_envelope(
            document_bytes=docx_bytes,
            document_name=f"{safe_name}.docx",
            email_subject=payload.email_subject.strip() or f"Please sign: {report.title}",
            signers=signers,
        )
    except docusign.DocuSignError as exc:
        record_audit(
            db,
            user_id=user.id,
            matter_id=report.matter_id,
            action="signature.sent",
            resource_type="report",
            resource_id=report.id,
            outcome="failed",
            detail={"error": str(exc)[:500]},
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    envelope = SignatureEnvelope(
        matter_id=report.matter_id,
        report_id=report.id,
        envelope_id=sent["envelope_id"],
        status=sent["status"],
        signers_json=signers,
        sent_by=user.id,
        status_checked_at=datetime.now(timezone.utc),
    )
    db.add(envelope)
    db.commit()
    db.refresh(envelope)
    record_audit(
        db,
        user_id=user.id,
        matter_id=report.matter_id,
        action="signature.sent",
        resource_type="report",
        resource_id=report.id,
        detail={"envelope_id": envelope.envelope_id, "signer_count": len(signers)},
    )
    return _serialize_envelope(envelope)


@router.get("/matters/{matter_id}/signatures")
def list_matter_signatures(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_matter_access(matter_id, user, db, min_permission="viewer")
    rows = (
        db.query(SignatureEnvelope)
        .filter(SignatureEnvelope.matter_id == matter_id)
        .order_by(SignatureEnvelope.id.desc())
        .all()
    )
    return [_serialize_envelope(e) for e in rows]


@router.post("/signatures/{signature_id}/refresh")
def refresh_signature_status(
    signature_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    envelope = db.get(SignatureEnvelope, signature_id)
    if envelope is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Signature envelope not found.")
    require_matter_access(envelope.matter_id, user, db, min_permission="viewer")
    try:
        client = docusign.get_client()
        latest = client.get_envelope(envelope.envelope_id)
    except docusign.DocuSignNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except docusign.DocuSignError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    previous = envelope.status
    now = datetime.now(timezone.utc)
    envelope.status = latest["status"] or previous
    envelope.status_checked_at = now
    if envelope.status == "completed" and envelope.completed_at is None:
        envelope.completed_at = now
    db.add(envelope)
    db.commit()
    db.refresh(envelope)
    if envelope.status != previous:
        record_audit(
            db,
            user_id=user.id,
            matter_id=envelope.matter_id,
            action="signature.status_changed",
            resource_type="signature_envelope",
            resource_id=envelope.id,
            detail={"envelope_id": envelope.envelope_id, "from": previous, "to": envelope.status},
        )
    return _serialize_envelope(envelope)
