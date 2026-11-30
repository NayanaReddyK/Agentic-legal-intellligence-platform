"""FastAPI service for the Indian Legal Intelligence web client."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


app = FastAPI(
    title="Indian Legal Intelligence API",
    description="Source-grounded research over the locally indexed Indian-law corpus.",
    version="0.1.0",
)

origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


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
    question: str
    answer: str
    limitation: str = ""
    citations: list[Citation]
    abstained: bool
    citation_quote_check: str = "none_verified"
    retrieved_count: int = 0
    workflow: list[WorkflowStep] = Field(default_factory=list)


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
def research(request: ResearchRequest) -> dict[str, Any]:
    try:
        from app.agents.legal_research import answer_legal_question

        return answer_legal_question(request.question, k=request.k)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Research unavailable: {exc}") from exc
