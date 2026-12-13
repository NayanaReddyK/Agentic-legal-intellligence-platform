"""FastAPI service for the Indian Legal Intelligence web client."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.analysis import router as analysis_router
from app.api.auth import router as auth_router
from app.api.document_insights import router as document_insights_router
from app.api.documents import router as documents_router
from app.api.matters import router as matters_router
from app.api.signatures import router as signatures_router
from app.auth.deps import get_current_user
from app.auth.security import decode_access_token
from app.db.models import ResearchRecord, User
from app.db.session import get_db, init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Indian Legal Intelligence API",
    description="Source-grounded research and matter workspace over the locally indexed Indian-law corpus.",
    version="0.2.0",
    lifespan=lifespan,
)

origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)

app.include_router(auth_router)
app.include_router(matters_router)
app.include_router(documents_router)
app.include_router(document_insights_router)
app.include_router(analysis_router)
app.include_router(signatures_router)


class ResearchRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    k: int = Field(default=5, ge=1, le=10)


class Citation(BaseModel):
    id: str
    act: str
    year: str | int | None = None
    section: str
    title: str
    text: str
    quoted_passage: str = ""
    quote_verified: bool = False
    source_url: str = ""
    mirror_url: str = ""
    source_publisher: str = ""
    source_warning: str = ""
    distance: float | None = None


class WorkflowStep(BaseModel):
    name: str
    status: str
    detail: str


class ResearchResponse(BaseModel):
    research_id: int | None = None
    question: str
    answer: str
    limitation: str = ""
    citations: list[Citation]
    abstained: bool
    answer_status: str = "withheld"
    withheld_reason: str = ""
    citation_quote_check: str = "none_verified"
    retrieved_count: int = 0
    workflow: list[WorkflowStep] = Field(default_factory=list)
    feedback: str = ""


class ResearchFeedbackRequest(BaseModel):
    feedback: str = Field(pattern="^(helpful|needs_review|inaccurate)$")
    comment: str = Field(default="", max_length=2000)


def _get_optional_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
        uid = int(payload.get("sub", 0))
    except Exception:
        return None
    user = db.get(User, uid)
    return user if user and user.status == "active" else None


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "indian-legal-intelligence"}


@app.get("/api/corpus")
def corpus() -> dict[str, Any]:
    try:
        from app.agents.legal_research import corpus_inventory

        return corpus_inventory()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Corpus unavailable: {exc}") from exc


@app.post("/api/research", response_model=ResearchResponse)
def research(
    request: ResearchRequest,
    user: User | None = Depends(_get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        from app.agents.legal_research import answer_legal_question

        res = answer_legal_question(request.question, k=request.k)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Research unavailable: {exc}") from exc

    rec = ResearchRecord(
        user_id=user.id if user else None,
        question=res["question"],
        answer=res["answer"],
        limitation=res.get("limitation", ""),
        citations_json=res.get("citations") or [],
        workflow_json=res.get("workflow") or [],
        abstained=1 if res.get("abstained") else 0,
        citation_quote_check=res.get("citation_quote_check", "none_verified"),
        retrieved_count=int(res.get("retrieved_count") or 0),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {**res, "research_id": rec.id, "feedback": rec.feedback}


@app.get("/api/research/history")
def research_history(
    limit: int = 20,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        db.query(ResearchRecord)
        .filter(ResearchRecord.user_id == user.id)
        .order_by(ResearchRecord.id.desc())
        .limit(max(1, min(limit, 50)))
        .all()
    )
    return [
        {
            "research_id": r.id,
            "question": r.question,
            "answer": r.answer,
            "limitation": r.limitation,
            "citations": r.citations_json,
            "workflow": r.workflow_json,
            "abstained": bool(r.abstained),
            "answer_status": "withheld" if r.abstained else "grounded",
            "citation_quote_check": r.citation_quote_check,
            "retrieved_count": r.retrieved_count,
            "feedback": r.feedback,
            "feedback_comment": r.feedback_comment,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@app.post("/api/research/{research_id}/feedback")
def research_feedback(
    research_id: int,
    payload: ResearchFeedbackRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = db.get(ResearchRecord, research_id)
    if rec is None or (rec.user_id is not None and rec.user_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail="Research record not found.")
    rec.feedback = payload.feedback
    rec.feedback_comment = payload.comment.strip()
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {
        "research_id": rec.id,
        "feedback": rec.feedback,
        "feedback_comment": rec.feedback_comment,
    }
