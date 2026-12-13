"""Matter document upload, parsing, metadata preview, and controlled download routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, record_audit, require_matter_access
from app.core.parser import load_contract_pages, segment_clauses
from app.core.storage import resolve_private_path, save_private_upload
from app.db.models import Document, User
from app.db.session import get_db

router = APIRouter(tags=["documents"])


def _serialize_doc(doc: Document, *, include_clauses: bool = False) -> dict:
    meta = doc.metadata_json or {}
    out = {
        "id": doc.id,
        "matter_id": doc.matter_id,
        "title": doc.title,
        "filename": doc.filename,
        "doc_type": doc.doc_type,
        "file_hash": doc.file_hash,
        "version": doc.version,
        "status": doc.status,
        "page_count": meta.get("page_count", 0),
        "clause_count": meta.get("clause_count", 0),
        "ocr_required": meta.get("ocr_required", False),
        "created_at": doc.created_at.isoformat(),
    }
    if include_clauses:
        out["preamble"] = meta.get("preamble", "")
        out["clauses"] = meta.get("clauses", [])
    return out


@router.get("/matters/{matter_id}/documents")
def list_matter_documents(
    matter_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_matter_access(matter_id, user, db, min_permission="viewer")
    docs = (
        db.query(Document)
        .filter(Document.matter_id == matter_id)
        .order_by(Document.created_at.desc())
        .all()
    )
    return [_serialize_doc(d) for d in docs]


@router.post("/matters/{matter_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_matter_document(
    matter_id: int,
    file: UploadFile = File(...),
    title: str = Form(default=""),
    doc_type: str = Form(default="contract"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_matter_access(matter_id, user, db, min_permission="editor")
    raw_bytes = await file.read()
    try:
        stored = save_private_upload(matter_id, file.filename or "document.txt", raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    path = resolve_private_path(str(stored["file_key"]))
    try:
        pages = load_contract_pages(str(path))
        full_text = "\n".join(p["text"] for p in pages)
        ocr_required = not full_text.strip()
        segmented = segment_clauses(full_text, pages=pages) if not ocr_required else {"preamble": "", "clauses": []}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not parse uploaded file: {exc}",
        ) from exc

    existing_count = (
        db.query(Document)
        .filter(Document.matter_id == matter_id, Document.filename == str(stored["filename"]))
        .count()
    )
    doc = Document(
        matter_id=matter_id,
        uploaded_by=user.id,
        title=(title.strip() or str(stored["filename"])),
        filename=str(stored["filename"]),
        file_key=str(stored["file_key"]),
        doc_type=doc_type.strip() or "contract",
        file_hash=str(stored["file_hash"]),
        version=existing_count + 1,
        status="needs_ocr" if ocr_required else "parsed",
        metadata_json={
            "bytes": stored["bytes"],
            "page_count": len(pages),
            "clause_count": len(segmented["clauses"]),
            "ocr_required": ocr_required,
            "preamble": segmented["preamble"],
            "clauses": segmented["clauses"],
        },
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    record_audit(
        db,
        user_id=user.id,
        matter_id=matter_id,
        action="document.uploaded",
        resource_type="document",
        resource_id=doc.id,
        detail={"filename": doc.filename, "version": doc.version, "file_hash": doc.file_hash},
    )
    return _serialize_doc(doc, include_clauses=True)


@router.get("/documents/{document_id}")
def get_document(
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    require_matter_access(doc.matter_id, user, db, min_permission="viewer")
    return _serialize_doc(doc, include_clauses=True)


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    require_matter_access(doc.matter_id, user, db, min_permission="viewer")
    path = resolve_private_path(doc.file_key)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file is missing.")
    record_audit(
        db,
        user_id=user.id,
        matter_id=doc.matter_id,
        action="document.downloaded",
        resource_type="document",
        resource_id=doc.id,
    )
    return FileResponse(path=str(path), filename=doc.filename)


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    require_matter_access(doc.matter_id, user, db, min_permission="editor")
    matter_id = doc.matter_id
    filename = doc.filename
    try:
        resolve_private_path(doc.file_key).unlink(missing_ok=True)
    except Exception:
        pass

    db.delete(doc)
    db.commit()
    record_audit(
        db,
        user_id=user.id,
        matter_id=matter_id,
        action="document.deleted",
        resource_type="document",
        resource_id=document_id,
        detail={"filename": filename},
    )
    return {"status": "deleted", "document_id": document_id}
