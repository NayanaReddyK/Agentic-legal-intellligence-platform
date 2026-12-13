"""Per-document plain-English summary and document-grounded Q&A routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, record_audit, require_matter_access
from app.db.models import Document, Finding, User
from app.db.session import get_db

router = APIRouter(tags=["document-insights"])


class AskDocumentRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    law_mode: str = Field(default="auto", pattern="^(auto|on|off)$")


def _matter_document(matter_id: int, document_id: int, user: User, db: Session, min_permission: str) -> Document:
    require_matter_access(matter_id, user, db, min_permission=min_permission)
    doc = db.get(Document, document_id)
    # A document id from another matter is reported as missing, not forbidden, so ids do not leak.
    if doc is None or doc.matter_id != matter_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found in this matter.")
    return doc


def _require_text(doc: Document) -> dict:
    meta = doc.metadata_json or {}
    if doc.status == "needs_ocr" or meta.get("ocr_required"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Document has no extractable text layer; OCR is required first.",
        )
    return meta


@router.get("/matters/{matter_id}/documents/{document_id}/summary")
def get_document_summary(
    matter_id: int,
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = _matter_document(matter_id, document_id, user, db, "viewer")
    return {"document_id": doc.id, "summary": (doc.metadata_json or {}).get("summary")}


@router.post("/matters/{matter_id}/documents/{document_id}/summary")
def generate_summary(
    matter_id: int,
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    from app.agents.doc_insights import generate_document_summary

    doc = _matter_document(matter_id, document_id, user, db, "editor")
    meta = _require_text(doc)
    findings = [
        {
            "clause_id": f.clause_id,
            "issue": f.issue,
            "explanation": f.explanation,
            "severity": f.severity,
            "status": f.status,
            "validation_status": f.validation_status,
        }
        for f in db.query(Finding)
        .filter(
            Finding.document_id == doc.id,
            # SQLite reuses ids of deleted documents and does not cascade without the FK pragma,
            # so findings left behind by an earlier document with this id must be excluded.
            Finding.matter_id == doc.matter_id,
            Finding.created_at >= doc.created_at,
        )
        .order_by(Finding.id.desc())
        .all()
    ]
    try:
        summary = generate_document_summary(
            title=doc.title,
            preamble=meta.get("preamble", ""),
            clauses=meta.get("clauses", []),
            findings=findings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Summary generation failed: {exc}",
        ) from exc

    summary["generated_by"] = user.id
    summary["document_version"] = doc.version
    doc.metadata_json = {**meta, "summary": summary}
    db.add(doc)
    db.commit()
    record_audit(
        db,
        user_id=user.id,
        matter_id=matter_id,
        action="document.summary_generated",
        resource_type="document",
        resource_id=doc.id,
        detail={"risks_source": summary["risks_source"], "risk_count": len(summary["risks"])},
    )
    return {"document_id": doc.id, "summary": summary}


@router.post("/matters/{matter_id}/documents/{document_id}/ask")
def ask_document(
    matter_id: int,
    document_id: int,
    payload: AskDocumentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    from app.agents.doc_insights import answer_document_question

    doc = _matter_document(matter_id, document_id, user, db, "viewer")
    meta = _require_text(doc)
    try:
        result = answer_document_question(
            title=doc.title,
            preamble=meta.get("preamble", ""),
            clauses=meta.get("clauses", []),
            question=payload.question,
            law_mode=payload.law_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Document Q&A unavailable: {exc}",
        ) from exc

    record_audit(
        db,
        user_id=user.id,
        matter_id=matter_id,
        action="document.question_answered",
        resource_type="document",
        resource_id=doc.id,
        detail={
            "question": payload.question[:300],
            "answer_status": result["answer_status"],
            "law_consulted": result["law_consulted"],
            "document_citations": len(result["document_citations"]),
            "law_citations": len(result["law_citations"]),
        },
    )
    return {"document_id": doc.id, **result}
