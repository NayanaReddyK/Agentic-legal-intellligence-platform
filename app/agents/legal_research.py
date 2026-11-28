"""Grounded question answering over the locally indexed Indian law corpus."""

from __future__ import annotations

from typing import Any

from app.core.cache import cached_ask
from app.core.jsonutil import extract_json
from app.rag.search import _col, search


SYSTEM = """You are a careful legal research assistant for Indian law.
Answer only from the supplied source passages. Do not use outside knowledge,
invent legal provisions, or imply the corpus is complete or current beyond the
metadata shown. If the passages do not answer the question, say the available
corpus is insufficient. Distinguish what the text expressly says from any
limited inference. Return JSON only with keys: answer (string),
source_ids (array of supplied source IDs), and limitation (string)."""


def corpus_inventory() -> dict[str, Any]:
    """Summarize the local index so the UI can show its actual, limited coverage."""
    records = _col.get(include=["metadatas"])
    metadatas = records.get("metadatas") or []
    instruments = sorted({
        str(meta.get("act") or "Unlabelled instrument")
        for meta in metadatas if isinstance(meta, dict)
    })
    return {"indexed_records": len(records.get("ids") or []), "instruments": instruments}


def answer_legal_question(question: str, *, k: int = 5) -> dict[str, Any]:
    """Retrieve source passages and produce an answer citing only those records."""
    question = question.strip()
    if not question:
        raise ValueError("Enter a legal question.")
    if k < 1 or k > 10:
        raise ValueError("k must be between 1 and 10.")

    hits = search(question, k=k, mode="dense")
    sources = []
    for idx, hit in enumerate(hits, start=1):
        meta = hit.get("meta") or {}
        sources.append({
            "id": f"S{idx}",
            "act": meta.get("act", "Unknown instrument"),
            "year": meta.get("year", ""),
            "section": meta.get("section", ""),
            "title": meta.get("title", ""),
            "text": hit.get("text", ""),
            "source_url": meta.get("source_url", ""),
            "mirror_url": meta.get("mirror_url", ""),
            "source_publisher": meta.get("source_publisher", ""),
            "distance": hit.get("distance"),
        })

    if not sources:
        return {
            "question": question,
            "answer": "The local legal corpus returned no source passages for this question.",
            "limitation": "No answer was generated because no evidence was retrieved.",
            "citations": [],
            "abstained": True,
        }

    evidence = "\n\n".join(
        f"[{s['id']}] {s['act']} {s['year']} section {s['section']} — {s['title']}\n{s['text']}"
        for s in sources
    )
    prompt = f"""Research question:
{question}

Retrieved legal sources (the only permitted evidence):
{evidence}

If the sources do not directly answer the question, state that clearly and
use an empty source_ids list. Cite only source IDs whose text supports the
answer. Mention uncertainty or missing context in limitation."""

    result = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=1200))
    if not isinstance(result, dict):
        raise ValueError("The research model returned an unexpected response.")

    answer = str(result.get("answer") or "The available sources do not answer this question.").strip()
    allowed = {s["id"]: s for s in sources}
    cited_ids = result.get("source_ids") if isinstance(result.get("source_ids"), list) else []
    cited_ids = dict.fromkeys(source_id for source_id in cited_ids if isinstance(source_id, str))
    citations = [allowed[source_id] for source_id in cited_ids if source_id in allowed]
    return {
        "question": question,
        "answer": answer,
        "limitation": str(result.get("limitation") or "").strip(),
        "citations": citations,
        "abstained": not citations,
        "retrieved_count": len(sources),
    }
