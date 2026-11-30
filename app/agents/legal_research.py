"""Grounded question answering over the locally indexed Indian law corpus."""

from __future__ import annotations

from typing import Any
import re

import chromadb
from app.core.cache import cached_ask
from app.core.jsonutil import extract_json
from app.rag.citation_checks import quote_occurs_in_source
from app.rag.search import _col, search, search_mca_history


_HISTORY_QUERY_RE = re.compile(
    r"\b(?:rules?|notifications?|amend(?:ed|ment|ments)?|forms?|"
    r"mgt-[a-z0-9-]*|adt-[a-z0-9-]*|inc-[a-z0-9-]*|buy[\s-]?back|"
    r"auditors?|beneficial|registered office|directors?|board report|"
    r"interested contracts?|differential rights|electronic books)\b",
    re.IGNORECASE,
)


SYSTEM = """You are a careful legal research assistant for Indian law.
Answer only from the supplied source passages. Do not use outside knowledge,
invent legal provisions, or imply the corpus is complete or current beyond the
metadata shown. Vaquill MCA history records are notifications/amendment
fragments, not consolidated current Rules. Use them only to describe what that
notification says; do not infer the complete current Rule from a fragment. If
the passages do not answer the question, say the available corpus is
insufficient. Distinguish what the text expressly says from any
limited inference. Return JSON only with keys: answer (string),
citations (array of objects with source_id and an exact contiguous quote),
and limitation (string). Every citation quote must be copied verbatim from
the identified source passage."""


def corpus_inventory() -> dict[str, Any]:
    """Summarize the local index so the UI can show its actual, limited coverage."""
    records = _col.get(include=["metadatas"])
    metadatas = records.get("metadatas") or []
    instruments = sorted({
        str(meta.get("act") or "Unlabelled instrument")
        for meta in metadatas if isinstance(meta, dict)
    })
    history_records = 0
    try:
        history = chromadb.PersistentClient(path="chroma_db").get_collection(
            "mca_regulatory_history"
        )
        history_records = history.count()
    except Exception:
        # The separate history collection is optional and must not make the
        # primary legal research endpoint unavailable.
        pass
    return {
        "indexed_records": len(records.get("ids") or []),
        "instruments": instruments,
        "historical_records": history_records,
        "historical_collection_note": (
            "Vaquill MCA notification/amendment fragments are searched as supplemental "
            "evidence for Rules-related questions. They are not consolidated or "
            "currentness-certified Rules text."
        ),
    }


def answer_legal_question(question: str, *, k: int = 5) -> dict[str, Any]:
    """Retrieve source passages and produce an answer citing only those records."""
    question = question.strip()
    if not question:
        raise ValueError("Enter a legal question.")
    if k < 1 or k > 10:
        raise ValueError("k must be between 1 and 10.")

    workflow = [{
        "name": "Scope",
        "status": "complete",
        "detail": "This request is answered only from the locally indexed corpus.",
    }]
    hits = search(question, k=k, mode="dense")
    history_hits = (
        search_mca_history(question, k=min(2, k))
        if _HISTORY_QUERY_RE.search(question)
        else []
    )
    if history_hits:
        # Both collections use normalized BGE vectors and cosine distance. Merge
        # the two lists by distance, then deduplicate at notification/provision level.
        merged, seen = [], set()
        for hit in sorted(
            hits + history_hits,
            key=lambda item: item.get("distance")
            if isinstance(item.get("distance"), (int, float))
            else 1.0,
        ):
            meta = hit.get("meta") or {}
            key = (
                meta.get("instrument_id", meta.get("act_id", meta.get("act", ""))),
                meta.get("chapter", ""),
                meta.get("section", ""),
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(hit)
            if len(merged) >= k:
                break
        hits = merged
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
            "source_warning": meta.get("corpus_usage_warning", ""),
            "distance": hit.get("distance"),
        })

    if not sources:
        return {
            "question": question,
            "answer": "The local legal corpus returned no source passages for this question.",
            "limitation": "No answer was generated because no evidence was retrieved.",
            "citations": [],
            "abstained": True,
            "workflow": workflow + [
                {
                    "name": "Retrieve",
                    "status": "complete",
                    "detail": "Dense BGE search returned no source passages.",
                },
                {
                    "name": "Synthesize",
                    "status": "skipped",
                    "detail": "No answer was generated without retrieved evidence.",
                },
                {
                    "name": "Verify citations",
                    "status": "skipped",
                    "detail": "There were no citations to check.",
                },
            ],
        }

    history_source_count = sum(bool(source["source_warning"]) for source in sources)
    workflow.append({
        "name": "Retrieve",
        "status": "attention" if history_source_count else "complete",
        "detail": (
            f"Dense BGE returned {len(sources) - history_source_count} principal-statute passage(s) "
            f"and {history_source_count} Vaquill notification/amendment fragment(s) "
            f"(requested up to {k} total)."
            + (" Fragment currentness is not verified." if history_source_count else "")
        ),
    })

    evidence = "\n\n".join(
        f"[{s['id']}] {s['act']} {s['year']} section {s['section']} — {s['title']}"
        f"\nSource-use warning: {s['source_warning']}\n{s['text']}"
        for s in sources
    )
    prompt = f"""Research question:
{question}

Retrieved legal sources (the only permitted evidence):
{evidence}

If the sources do not directly answer the question, state that clearly and
return an empty citations list. For each cited source, provide an exact,
contiguous quotation of at least 20 characters from that same passage. Do not
paraphrase inside a quotation. Mention uncertainty or missing context in limitation."""

    result = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=1200))
    if not isinstance(result, dict):
        raise ValueError("The research model returned an unexpected response.")

    answer = str(result.get("answer") or "The available sources do not answer this question.").strip()
    allowed = {s["id"]: s for s in sources}
    proposed = result.get("citations") if isinstance(result.get("citations"), list) else []
    citations = []
    invalid_quote_count = 0
    seen_ids: set[str] = set()
    for citation in proposed:
        if not isinstance(citation, dict):
            invalid_quote_count += 1
            continue
        source_id = citation.get("source_id")
        quote = citation.get("quote")
        if not isinstance(source_id, str) or source_id not in allowed or not isinstance(quote, str):
            invalid_quote_count += 1
            continue
        if source_id in seen_ids:
            continue
        if not quote_occurs_in_source(quote, allowed[source_id]["text"]):
            invalid_quote_count += 1
            continue
        seen_ids.add(source_id)
        citations.append({**allowed[source_id], "quoted_passage": quote, "quote_verified": True})

    limitation = str(result.get("limitation") or "").strip()
    if any(source["source_warning"] for source in citations):
        warning = (
            " Vaquill MCA history citations are notification/amendment fragments; "
            "they do not establish the complete current wording of a Rule."
        )
        limitation = f"{limitation}{warning}".strip()
    if invalid_quote_count:
        warning = f"{invalid_quote_count} citation quotation(s) failed the source-text check and were removed."
        limitation = f"{limitation} {warning}".strip()
    workflow.extend([
        {
            "name": "Synthesize",
            "status": "complete",
            "detail": "The answer was generated with retrieved passages as its permitted evidence.",
        },
        {
            "name": "Verify citations",
            "status": "complete" if citations and not invalid_quote_count else "attention",
            "detail": (
                f"Verified exact quotes for {len(citations)} cited source(s)."
                if citations and not invalid_quote_count
                else (
                    f"No verified citation was retained; {invalid_quote_count} proposed quote(s) failed the exact-text check."
                    if invalid_quote_count
                    else "The model did not cite a source, so no quote could be checked."
                )
            ),
        },
    ])
    return {
        "question": question,
        "answer": answer,
        "limitation": limitation,
        "citations": citations,
        "abstained": not citations,
        "citation_quote_check": "passed" if citations and not invalid_quote_count else (
            "partial" if citations else "none_verified"
        ),
        "retrieved_count": len(sources),
        "workflow": workflow,
    }
