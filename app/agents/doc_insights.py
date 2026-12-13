"""Plain-English document summaries and question answering grounded in one document's own text."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import re

from rank_bm25 import BM25Okapi

from app.agents.legal_research import _verify_answer_support
from app.core import llm
from app.core.cache import cached_ask
from app.core.jsonutil import extract_json
from app.rag.citation_checks import quote_occurs_in_source


SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
REVIEW_RANK = {"accepted": 0, "edited": 0, "pending": 1}
MAX_SUMMARY_CHARS = 14000
CHUNK_CHARS = 1400
CHUNK_OVERLAP = 200

_LAW_QUERY_RE = re.compile(
    r"\b(?:law|legal(?:ly)?|statut\w*|act|section|enforceab\w*|valid(?:ity)?|void|lawful|"
    r"unlawful|illegal|compl(?:y|ies|iance)|stamp\s+duty|companies\s+act|contract\s+act|"
    r"arbitration|penalt\w*|regulat\w*|rbi|sebi|fema)\b",
    re.IGNORECASE,
)

SUMMARY_SYSTEM = """You summarise a single legal document for a busy client in plain English.
Use only the document text supplied. Do not add legal advice or outside facts. When the
document is silent on a topic, say "Not stated in the document." Keep each field short
enough that the whole summary fits on one page. Return JSON only."""

QA_SYSTEM = """You answer questions about ONE uploaded document.
What the document says may come only from the document excerpts (ids starting with D).
What the law says may come only from the statute passages (ids starting with L), when any
are supplied. Never use outside knowledge and never attribute statute text to the
document or document text to a statute. If the excerpts do not answer the question, say
the document does not address it and return empty citation lists. Return JSON only with
keys: answer (string), document_citations (array of {source_id, quote}), law_citations
(array of {source_id, quote}), limitation (string). Every quote must be an exact,
contiguous copy of at least 20 characters from the passage named by source_id."""


def _robust_ask(prompt: str, system: str = "", max_tokens: int = 1500, **_: Any) -> str:
    """Ask the model, bypassing the cache when it holds an empty or JSON-less reply.

    Reasoning models can spend their whole budget thinking and return nothing; the cache
    then stores that empty reply forever, so retry live with a larger budget.
    """
    reply = cached_ask(prompt, system=system, max_tokens=max_tokens)
    if reply and ("{" in reply or "[" in reply):
        return reply
    return llm.ask(prompt, system=system, max_tokens=int(max_tokens * 1.5)) or ""


def _ask_json(prompt: str, *, system: str, max_tokens: int) -> Any:
    reply = _robust_ask(prompt, system=system, max_tokens=max_tokens)
    try:
        return extract_json(reply)
    except ValueError:
        return extract_json(llm.ask(prompt, system=system, max_tokens=int(max_tokens * 1.5)) or "")


def _clip(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _clause_label(clause: dict[str, Any]) -> str:
    number = clause.get("number") or ""
    heading = clause.get("heading") or "Clause"
    return f"Clause {number} – {heading}" if number else heading


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def _risks_from_findings(findings: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    """Deduplicate review findings across analysis runs and keep the most serious ones."""
    seen: set[tuple[str, str]] = set()
    ordered = sorted(
        (f for f in findings if f.get("status") != "rejected"),
        key=lambda f: (
            SEVERITY_RANK.get(str(f.get("severity") or "").lower(), 4),
            0 if f.get("clause_id") else 1,
            REVIEW_RANK.get(str(f.get("status") or ""), 2),
        ),
    )
    risks = []
    for f in ordered:
        key = (str(f.get("clause_id") or ""), _clip(f.get("issue"), 200).casefold())
        if key in seen:
            continue
        seen.add(key)
        risks.append({
            "risk": _clip(f.get("issue"), 200),
            "detail": _clip(f.get("explanation"), 260),
            "severity": str(f.get("severity") or "medium").lower(),
            "clause_refs": [f["clause_id"]] if f.get("clause_id") else [],
            "review_status": str(f.get("status") or "pending"),
            "validation_status": str(f.get("validation_status") or ""),
            "source": "review",
        })
        if len(risks) >= limit:
            break
    return risks


def _section(raw: Any, valid_refs: set[str]) -> dict[str, Any]:
    if isinstance(raw, str):
        raw = {"text": raw}
    if not isinstance(raw, dict):
        raw = {}
    refs = [r for r in (raw.get("clause_refs") or []) if isinstance(r, str) and r in valid_refs]
    return {"text": _clip(raw.get("text") or "Not stated in the document.", 420), "clause_refs": refs}


def generate_document_summary(
    *,
    title: str,
    preamble: str,
    clauses: list[dict[str, Any]],
    findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a one-page summary; risks come from review findings when the document has them."""
    if not (preamble or "").strip() and not clauses:
        raise ValueError("The document has no extracted text to summarise.")

    parts = [f"[Preamble]\n{_clip(preamble, 1500)}"] if (preamble or "").strip() else []
    budget = MAX_SUMMARY_CHARS - sum(len(p) for p in parts)
    per_clause = max(400, budget // max(1, len(clauses)))
    for clause in clauses:
        parts.append(f"[{clause.get('id')}] {_clause_label(clause)}\n{_clip(clause.get('text'), per_clause)}")
    document_text = "\n\n".join(parts)[:MAX_SUMMARY_CHARS]

    review_risks = _risks_from_findings(findings or [])
    risk_instruction = (
        "Leave risks as an empty list; risks are supplied separately from the lawyer review."
        if review_risks
        else "List up to 5 main risks for a party signing this document, each with severity "
        "(high|medium|low) and clause_refs."
    )
    prompt = f"""Document title: {title}

Document text (clause ids in square brackets):
{document_text}

Write a plain-English summary. Use clause_refs to name the clause ids each point relies on.
{risk_instruction}
Return JSON only:
{{"overview": str,
 "parties": [{{"name": str, "role": str}}],
 "term": {{"text": str, "clause_refs": [str]}},
 "payment": {{"text": str, "clause_refs": [str]}},
 "key_obligations": [{{"party": str, "obligation": str, "clause_refs": [str]}}],
 "termination": {{"text": str, "clause_refs": [str]}},
 "risks": [{{"risk": str, "severity": str, "clause_refs": [str]}}]}}"""

    out = _ask_json(prompt, system=SUMMARY_SYSTEM, max_tokens=2500)
    if not isinstance(out, dict):
        raise ValueError("The summary model returned an unexpected response.")

    valid_refs = {str(c.get("id")) for c in clauses if c.get("id")} | {"Preamble"}
    parties = [
        {"name": _clip(p.get("name"), 120), "role": _clip(p.get("role"), 120)}
        for p in (out.get("parties") or [])
        if isinstance(p, dict) and p.get("name")
    ][:6]
    obligations = [
        {
            "party": _clip(o.get("party"), 80),
            "obligation": _clip(o.get("obligation"), 240),
            "clause_refs": [r for r in (o.get("clause_refs") or []) if isinstance(r, str) and r in valid_refs],
        }
        for o in (out.get("key_obligations") or [])
        if isinstance(o, dict) and o.get("obligation")
    ][:8]
    if review_risks:
        risks, risks_source = review_risks, "review_findings"
    else:
        risks = [
            {
                "risk": _clip(r.get("risk"), 200),
                "detail": "",
                "severity": str(r.get("severity") or "medium").lower(),
                "clause_refs": [x for x in (r.get("clause_refs") or []) if isinstance(x, str) and x in valid_refs],
                "review_status": "",
                "validation_status": "",
                "source": "model",
            }
            for r in (out.get("risks") or [])
            if isinstance(r, dict) and r.get("risk")
        ][:5]
        risks_source = "model"

    return {
        "overview": _clip(out.get("overview") or "", 600),
        "parties": parties,
        "term": _section(out.get("term"), valid_refs),
        "payment": _section(out.get("payment"), valid_refs),
        "key_obligations": obligations,
        "termination": _section(out.get("termination"), valid_refs),
        "risks": risks,
        "risks_source": risks_source,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "disclaimer": "AI-generated summary for orientation only; read the clauses cited before relying on it.",
    }


# ---------------------------------------------------------------------------
# Ask this document
# ---------------------------------------------------------------------------

_SUFFIXES = ("ations", "ation", "ions", "ion", "ing", "ed", "es", "e", "s")


def _stem(token: str) -> str:
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", (text or "").lower())]


def _windows(text: str) -> list[str]:
    text = (text or "").strip()
    if len(text) <= CHUNK_CHARS:
        return [text] if text else []
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + CHUNK_CHARS)
        if end < len(text):
            space = text.rfind(" ", start + CHUNK_CHARS // 2, end)
            end = space if space > start else end
        out.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return out


def document_chunks(preamble: str, clauses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split the stored document into retrievable passages that keep their clause identity."""
    chunks: list[dict[str, Any]] = []
    for part in _windows(preamble):
        chunks.append({"clause_id": "Preamble", "label": "Preamble", "text": part, "page_start": None, "page_end": None})
    for clause in clauses:
        for part in _windows(clause.get("text") or ""):
            chunks.append({
                "clause_id": str(clause.get("id") or ""),
                "label": _clause_label(clause),
                "text": part,
                "page_start": clause.get("page_start"),
                "page_end": clause.get("page_end"),
            })
    return chunks


def _dense_ranking(question: str, chunks: list[dict[str, Any]]) -> list[int] | None:
    try:
        from app.rag.search import PREFIX, _get_model

        model = _get_model()
        if model is None:
            return None
        q = model.encode([PREFIX + question], normalize_embeddings=True)[0]
        docs = model.encode([f"{c['label']}\n{c['text']}" for c in chunks], normalize_embeddings=True)
        scores = (docs @ q).tolist()
        return sorted(range(len(chunks)), key=scores.__getitem__, reverse=True)
    except Exception:
        return None


def retrieve_document_chunks(question: str, chunks: list[dict[str, Any]], k: int = 5) -> list[dict[str, Any]]:
    """Rank this document's passages with BM25, fused with BGE dense scores when available."""
    if len(chunks) <= k:
        return list(chunks)
    bm25 = BM25Okapi([_tokens(f"{c['label']} {c['text']}") or ["_"] for c in chunks])
    lexical_scores = bm25.get_scores(_tokens(question))
    lexical = sorted(range(len(chunks)), key=lambda i: lexical_scores[i], reverse=True)
    rankings = [lexical]
    dense = _dense_ranking(question, chunks)
    if dense:
        rankings.append(dense)
    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking, 1):
            fused[idx] = fused.get(idx, 0.0) + 1 / (60 + rank)
    top = sorted(fused, key=fused.__getitem__, reverse=True)[:k]
    return [chunks[i] for i in sorted(top)]


def _law_queries(question: str, context: str) -> list[str]:
    """Rewrite a question about a clause into statutory search terms (e.g. 'restraint of trade')."""
    prompt = (
        "Rewrite this question about a contract clause into up to two short Indian statutory search "
        "queries. Use the wording a bare Act would use, not modern contract jargon: for example "
        "'non-compete' becomes 'agreement in restraint of trade void', 'liquidated damages' becomes "
        "'compensation for breach of contract where penalty stipulated for', and 'indemnity' becomes "
        "'contract of indemnity'. Name the likely Act. Do not answer the question.\n"
        f"Question: {question}\nClause: {_clip(context, 500)}\n"
        'Return JSON only: {"queries": [str]}'
    )
    try:
        out = _ask_json(prompt, system="Return JSON only.", max_tokens=700)
        raw = out.get("queries") if isinstance(out, dict) else None
        return [str(q).strip() for q in (raw if isinstance(raw, list) else []) if str(q).strip()][:2]
    except Exception:
        return []


def _statute_sources(question: str, context: str = "", k: int = 3) -> list[dict[str, Any]]:
    from app.rag.search import search

    queries = _law_queries(question, context) + [question]
    hits, seen = [], set()
    for query in queries:
        for hit in search(query, k=k, mode="dense"):
            meta = hit.get("meta") or {}
            key = (meta.get("act"), meta.get("section"))
            if key not in seen:
                seen.add(key)
                hits.append(hit)
    hits.sort(key=lambda h: h["distance"] if isinstance(h.get("distance"), (int, float)) else 1.0)

    sources = []
    for hit in hits[:k]:
        distance = hit.get("distance")
        if isinstance(distance, (int, float)) and distance > 0.6:
            continue
        meta = hit.get("meta") or {}
        sources.append({
            "act": meta.get("act", "Unknown instrument"),
            "year": meta.get("year", ""),
            "section": meta.get("section", ""),
            "title": meta.get("title", ""),
            "text": hit.get("text", ""),
            "source_url": meta.get("source_url", ""),
            "source_warning": meta.get("source_warning") or meta.get("corpus_usage_warning", ""),
        })
    return sources


def _quote_window(quote: str, text: str, width: int = 600) -> str:
    """Return a slice of the passage around the quote so the verifier sees it within its limit."""
    if len(text) <= width:
        return text
    probe = re.sub(r"\s+", " ", quote).strip()[:40].casefold()
    flat = re.sub(r"\s+", " ", text)
    pos = flat.casefold().find(probe)
    if pos < 0:
        return flat[:width]
    start = max(0, pos - (width - len(quote)) // 2)
    return flat[start:start + width]


def needs_law(question: str, law_mode: str) -> bool:
    if law_mode == "on":
        return True
    if law_mode == "off":
        return False
    return bool(_LAW_QUERY_RE.search(question))


def answer_document_question(
    *,
    title: str,
    preamble: str,
    clauses: list[dict[str, Any]],
    question: str,
    law_mode: str = "auto",
    k: int = 5,
) -> dict[str, Any]:
    """Answer from this document only; withhold unless quotes match and the verifier confirms support."""
    question = (question or "").strip()
    if not question:
        raise ValueError("Enter a question about this document.")
    if law_mode not in {"auto", "on", "off"}:
        raise ValueError("law_mode must be auto, on, or off.")

    chunks = document_chunks(preamble, clauses)
    workflow = [{
        "name": "Scope",
        "status": "complete",
        "detail": f"Answering only from '{title}'" + (" and, where needed, the local statute corpus." if law_mode != "off" else "."),
    }]
    if not chunks:
        raise ValueError("The document has no extracted text to search.")

    doc_sources = [
        {**c, "id": f"D{i}"} for i, c in enumerate(retrieve_document_chunks(question, chunks, k=k), start=1)
    ]
    law_sources: list[dict[str, Any]] = []
    law_requested = needs_law(question, law_mode)
    law_error = ""
    if law_requested:
        try:
            top = retrieve_document_chunks(question, chunks, k=1)
            context = f"{top[0]['label']}: {top[0]['text']}" if top else ""
            law_sources = [{**s, "id": f"L{i}"} for i, s in enumerate(_statute_sources(question, context), start=1)]
        except Exception as exc:
            law_error = f"Statute search was unavailable ({exc.__class__.__name__})."
    workflow.append({
        "name": "Retrieve",
        "status": "attention" if law_error else "complete",
        "detail": (
            f"Selected {len(doc_sources)} of {len(chunks)} document passage(s)"
            + (f" and {len(law_sources)} statute passage(s)." if law_requested else "; statutes not consulted.")
            + (f" {law_error}" if law_error else "")
        ),
    })

    evidence = "\n\n".join(
        f"[{s['id']}] DOCUMENT {s['label']}"
        + (f" (page {s['page_start']})" if s.get("page_start") else "")
        + f"\n{s['text']}"
        for s in doc_sources
    )
    if law_sources:
        evidence += "\n\n" + "\n\n".join(
            f"[{s['id']}] STATUTE {s['act']} {s['year']} section {s['section']} — {s['title']}\n{s['text']}"
            for s in law_sources
        )
    prompt = f"""Document: {title}
Question: {question}

Passages (the only permitted evidence):
{evidence}

Answer in plain English. Support each statement about the document with a quote from a D
passage in document_citations. {"Use L passages only for what the law says, and cite them in law_citations." if law_sources else "No statute passages are supplied, so law_citations must be empty and you must not state what the law says."}"""

    result = _ask_json(prompt, system=QA_SYSTEM, max_tokens=1800)
    if not isinstance(result, dict):
        raise ValueError("The model returned an unexpected response.")
    answer = str(result.get("answer") or "").strip() or "The document does not address this question."
    limitation = str(result.get("limitation") or "").strip()

    def _check(proposed: Any, allowed: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
        kept, invalid, seen = [], 0, set()
        for item in proposed if isinstance(proposed, list) else []:
            if not isinstance(item, dict):
                invalid += 1
                continue
            sid, quote = item.get("source_id"), item.get("quote")
            if not isinstance(sid, str) or sid not in allowed or not isinstance(quote, str):
                invalid += 1
                continue
            if (sid, quote.strip()) in seen:
                continue
            if not quote_occurs_in_source(quote, allowed[sid]["text"]):
                invalid += 1
                continue
            seen.add((sid, quote.strip()))
            kept.append({**allowed[sid], "quote": quote.strip(), "quote_verified": True})
        return kept, invalid

    doc_cites, doc_invalid = _check(result.get("document_citations"), {s["id"]: s for s in doc_sources})
    law_cites, law_invalid = _check(result.get("law_citations"), {s["id"]: s for s in law_sources})
    invalid = doc_invalid + law_invalid

    verifier_input = [
        {"id": c["id"], "label": f"Document '{title}' {c['label']}", "act": title, "section": c["clause_id"],
         "text": _quote_window(c["quote"], c["text"])}
        for c in doc_cites
    ] + [
        {"id": c["id"], "act": c["act"], "section": c["section"], "text": _quote_window(c["quote"], c["text"])}
        for c in law_cites
    ]
    support = (
        _verify_answer_support(question, answer, verifier_input, ask=_robust_ask)
        if doc_cites
        else {"supported": False, "note": ""}
    )
    support_ok = support.get("supported") is True

    withheld_reason = ""
    if not doc_cites:
        withheld_reason = (
            f"None of the {doc_invalid} proposed document quotation(s) matched the document text."
            if doc_invalid
            else "The answer did not quote any clause of this document, so it could not be checked."
        )
    elif support.get("verifier_error"):
        withheld_reason = "The semantic support check could not be completed, so the answer was not confirmed against its quotes."
    elif not support_ok:
        withheld_reason = "The semantic support check found claims not established by the quoted clauses or statutes."
        if support.get("note"):
            limitation = f"{limitation} Semantic support check: {support['note']}".strip()
    if invalid:
        limitation = f"{limitation} {invalid} quotation(s) failed the source-text check and were removed.".strip()
    if any(c.get("source_warning") for c in law_cites):
        limitation = f"{limitation} Some statute passages carry a source-use warning; check currentness.".strip()
    if withheld_reason:
        answer = (
            "Answer withheld: the generated answer did not pass citation verification. "
            f"{withheld_reason} Read the retrieved clauses directly or ask a narrower question."
        )

    workflow.extend([
        {"name": "Synthesize", "status": "complete", "detail": "Generated an answer with the retrieved passages as the only evidence."},
        {
            "name": "Verify citations",
            "status": "complete" if doc_cites and support_ok and not invalid else "attention",
            "detail": (
                f"{len(doc_cites)} document quote(s) and {len(law_cites)} statute quote(s) matched their source text"
                + (f"; {invalid} removed" if invalid else "")
                + ("; semantic support confirmed." if support_ok else "; semantic support not confirmed.")
            ),
        },
        {
            "name": "Release answer",
            "status": "attention" if withheld_reason else "complete",
            "detail": f"Answer withheld. {withheld_reason}" if withheld_reason else "Answer released because its quotes and support were verified.",
        },
    ])

    def _doc_out(c: dict[str, Any]) -> dict[str, Any]:
        return {k: c.get(k) for k in ("id", "clause_id", "label", "page_start", "page_end", "quote", "quote_verified")}

    def _law_out(c: dict[str, Any]) -> dict[str, Any]:
        return {k: c.get(k) for k in ("id", "act", "year", "section", "title", "quote", "source_url", "source_warning", "quote_verified")}

    return {
        "question": question,
        "answer": answer,
        "limitation": limitation,
        "answer_status": "withheld" if withheld_reason else "grounded",
        "withheld_reason": withheld_reason,
        "document_citations": [_doc_out(c) for c in doc_cites],
        "law_citations": [_law_out(c) for c in law_cites],
        "law_consulted": bool(law_sources),
        "retrieved_passages": [
            {"id": s["id"], "clause_id": s["clause_id"], "label": s["label"]} for s in doc_sources
        ],
        "workflow": workflow,
    }
