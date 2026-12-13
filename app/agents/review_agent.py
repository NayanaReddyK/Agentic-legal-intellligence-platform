import re
from collections import Counter
from app.core import llm
from app.core.cache import cached_ask
from app.core.jsonutil import extract_json

SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "none": 3}

SYSTEM = (
    "You are an independent senior legal reviewer checking another assistant's findings about an Indian contract. "
    "Be strict. A source only 'supports' a claim if its own words establish that claim for the facts in the clause. "
    "Read the clause text yourself and check the claim against it. Reply with JSON only."
)


def _norm(s: str) -> str:
    for a, b in {"“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "–": "-"}.items():
        s = s.replace(a, b)
    s = re.sub(r"\d{1,2}\[", "", s).replace("]", "")      # drop footnote markers like 1[ ... ]
    return re.sub(r"\s+", " ", s).strip().lower()


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm(s))


def quote_matches_citation(f: dict, citation: dict) -> bool:
    """Code check: is the model's supporting quote really in this citation's source text?"""
    q = _norm(f.get("supporting_quote") or "")
    parts = [p for p in re.split(r"\.\.\.|…", q) if len(re.sub(r"[^a-z0-9]", "", p)) >= 12]
    if not parts:
        return False
    evidence = f.get("evidence") or {}
    if citation.get("ref") not in evidence:
        return False
    text = _squash(evidence.get(citation.get("ref"), ""))
    # The prompt asks for one source. Keep every excerpt in the same cited provision.
    return all(_squash(part) in text for part in parts)


def quote_verified(f: dict) -> bool:
    """Code check: is the model's supporting quote really in the cited source text?"""
    return any(quote_matches_citation(f, c) for c in f.get("citations", []))


def withhold_unverified_citations(f: dict) -> None:
    """Citations whose quote was not found in their source are not presented as law."""
    kept, unverified = [], []
    for c in f.get("citations") or []:
        (kept if quote_matches_citation(f, c) else unverified).append(c)
    f["citations"] = kept
    f["unverified_citations"] = unverified


def validate_citations(f: dict) -> list[dict]:
    """Keep citations only when their reference and text match a retrieved record."""
    evidence = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
    retrieved = set(f.get("retrieved") or [])
    valid, invalid = [], []
    for citation in f.get("citations") or []:
        if not isinstance(citation, dict):
            invalid.append({"citation": citation, "reason": "Citation is not a record."})
            continue
        ref = citation.get("ref")
        expected_ref = f"{citation.get('act', '')} s.{citation.get('section', '')}"
        reason = None
        if not ref or ref != expected_ref:
            reason = "Reference does not match its act and section fields."
        elif ref not in retrieved:
            reason = "Reference was not in the retrieved source list."
        elif not isinstance(evidence.get(ref), str) or not evidence[ref].strip():
            reason = "No source text was stored for this reference."
        if reason:
            invalid.append({**citation, "reason": reason})
        else:
            valid.append(citation)

    f["citations"] = valid
    f["invalid_citations"] = invalid
    f["citation_integrity"] = "rejected_invalid" if invalid else ("passed" if valid else "not_applicable")
    return invalid


def _check_applicability(todo: list[dict], clause_text: dict) -> dict:
    blocks = []
    for i, f in enumerate(todo):
        cites = "\n".join(f"  - {c['ref']}: {f['evidence'].get(c['ref'], '')[:700]}" for c in f["citations"]) or "  (none)"
        blocks.append(f"FINDING {i}\nClause text:\n{clause_text.get(f['clause_id'], '')[:1200]}\n"
                      f"Claim: {f['issue']}. {f['explanation']}\nCited sources:\n{cites}")
    prompt = f"""Check each finding.

1. "claim_matches_clause": true only if the claim correctly describes what the clause says, including WHICH
   PARTY is favoured or burdened and what each sub-clause actually provides. Re-read the clause; do not assume.
2. For every cited source give a verdict:
   "supports"   = the source's own words establish the claim for the facts actually in the clause
   "related"    = same topic, but it does not establish the claim
   "irrelevant" = about something else, or depends on facts the clause does not contain
3. "overstated": true if the claim says more than the sources support (for example calling a clause void or
   unenforceable, or adding a legal test not in the sources), OR if you believe the legal conclusion is wrong
   or contested for this kind of clause.

Return a JSON list: [{{"i": int, "claim_matches_clause": bool, "citations": [{{"ref": str, "verdict": str}}],
"overstated": bool, "note": "max 30 words"}}]

{chr(10).join(blocks)}"""
    out = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=4000, model=llm.REVIEW_MODEL))
    return {o["i"]: o for o in out}


def review(findings: list[dict], clauses: list[dict]) -> list[dict]:
    clause_text = {c["id"]: c["text"] for c in clauses}
    invalid_by_finding = {id(f): validate_citations(f) for f in findings}
    todo = [f for f in findings if f.get("has_issue") and f.get("clause_id")]
    try:
        results = _check_applicability(todo, clause_text) if todo else {}
        failed = None
    except Exception as e:
        results, failed = {}, str(e)[:150]

    todo_ids = {id(f): i for i, f in enumerate(todo)}
    for f in findings:
        if f.get("has_issue") is None:
            f["status"] = "unchecked"; continue
        if not f["has_issue"]:
            f["status"] = "no_issue"; continue
        if not f.get("clause_id"):
            f["status"] = "rule_based"; continue          # missing-clause findings come from code, not the model
        if failed:
            f["status"] = "unchecked"
            f["quote_verified"] = quote_verified(f)
            withhold_unverified_citations(f)
            note = f"Review step failed: {failed}"
            invalid = invalid_by_finding[id(f)]
            if invalid:
                refs = ", ".join(c.get("ref", "(missing reference)") for c in invalid)
                note += f" Citation integrity check removed invalid citation(s): {refs}."
            f["reviewer_note"] = note
            continue
        res = results.get(todo_ids[id(f)], {})
        verdicts = {c.get("ref"): c.get("verdict") for c in res.get("citations", [])}
        kept, dropped = [], []
        for c in f["citations"]:
            c["verdict"] = verdicts.get(c["ref"], "related")
            (dropped if c["verdict"] == "irrelevant" else kept).append(c)
        f["citations"], f["dropped_citations"] = kept, dropped
        f["quote_verified"] = quote_verified(f)
        f["overstated"] = bool(res.get("overstated"))
        f["claim_matches_clause"] = res.get("claim_matches_clause", True) is not False
        notes = [res.get("note", "")] if res.get("note") else []
        invalid = invalid_by_finding[id(f)]
        if invalid:
            refs = ", ".join(c.get("ref", "(missing reference)") for c in invalid)
            notes.append(f"Citation integrity check removed invalid citation(s): {refs}.")
        supported = any(c["verdict"] == "supports" for c in kept)
        withhold_unverified_citations(f)
        if f["unverified_citations"]:
            refs = ", ".join(c.get("ref", "(missing reference)") for c in f["unverified_citations"])
            notes.append(f"Not relied on: supporting quote was not found in {refs}.")
        f["reviewer_note"] = " ".join(notes)
        quote_supported = any(c["verdict"] == "supports" for c in f["citations"])
        if not f["claim_matches_clause"] or (f["overstated"] and not supported):
            f["status"] = "disputed"                      # reviewer thinks the finding is wrong: demote, keep for transparency
            f["original_severity"] = f["severity"]
            f["severity"], f["confidence"] = "low", "low"
        elif quote_supported and not f["overstated"]:
            f["status"] = "verified"
        elif supported:
            f["status"] = "needs_review"
            if f["overstated"]:
                f["confidence"] = "low"
        else:
            f["status"] = "commercial_risk"          # real concern, but no statute directly establishes it
    return findings


def _quote_in_source(quote: str, source_text: str) -> bool:
    from app.rag.citation_checks import quote_occurs_in_source

    if quote_occurs_in_source(quote, source_text):
        return True
    parts = [p for p in re.split(r"\.\.\.|…", quote or "") if len(re.sub(r"[^a-z0-9]", "", p.lower())) >= 20]
    return len(parts) > 1 and all(quote_occurs_in_source(p, source_text) for p in parts)


def verify_citations_for_drafting(findings: list[dict], clauses: list[dict], ask=None) -> list[dict]:
    """Run the research citation verifier on verified findings; only citations that pass may reach drafting.

    A citation passes when the reviewer said it supports the claim and the supporting quote occurs in
    its source text. The passing set must then pass the semantic support check, or none of it passes and
    the finding is no longer treated as verified."""
    from app.agents.legal_research import _verify_answer_support

    clause_text = {c["id"]: c.get("text", "") for c in clauses}
    for f in findings:
        f.setdefault("verified_citations", [])
        if f.get("status") != "verified" or not f.get("clause_id"):
            continue
        evidence = f.get("evidence") or {}
        passed = [c for c in f.get("citations") or []
                  if c.get("verdict") == "supports" and c.get("ref") in evidence
                  and _quote_in_source(f.get("supporting_quote") or "", evidence[c["ref"]])]
        if not passed:
            f["citation_verifier"] = {"supported": False, "note": "No cited quote occurs in its source text."}
        else:
            support = _verify_answer_support(
                f"Does Clause {f['clause_id']} carry this risk? Clause text: {clause_text.get(f['clause_id'], '')[:800]}",
                f"{f.get('issue', '')}. {f.get('explanation', '')}",
                [{"id": c["ref"], "label": c["ref"], "act": c.get("act", ""), "section": c.get("section", ""),
                  "text": evidence[c["ref"]]} for c in passed],
                ask=ask,
            )
            f["citation_verifier"] = support
            if support.get("supported"):
                f["verified_citations"] = passed
                for c in f.get("citations") or []:
                    c["verifier_passed"] = any(c is p for p in passed)
                continue
        for c in f.get("citations") or []:
            c["verifier_passed"] = False
        f["status"] = "needs_review"
        note = f"Citation verifier did not confirm support: {f['citation_verifier'].get('note') or 'no reason given'}"
        f["reviewer_note"] = f"{f.get('reviewer_note', '')} {note}".strip()
    return findings


STATUS_TEXT = {
    "verified": "Verified: cited statute supports the finding and the quoted words were found in the source.",
    "needs_review": "Needs lawyer review: statute is relevant, but the reviewer flagged the wording or the quote.",
    "commercial_risk": "Risk observation: no cited statute directly establishes this. Lawyer to judge.",
    "rule_based": "Gap detected by rule: expected clause is absent.",
    "disputed": "Disputed: the reviewer believes this finding is inaccurate or overstated. Shown for transparency only.",
    "unchecked": "Not checked: the review step failed.",
    "needs_human_review": "Needs human review: the automatic redraft failed the critic after 2 retries and was withheld.",
}


def build_report(meta: dict, findings: list[dict]) -> dict:
    issues = [f for f in findings if f.get("has_issue") is not False]
    issues.sort(key=lambda f: (f["status"] == "disputed", SEV_ORDER.get(f["severity"], 3), f["clause_id"] or "Z"))
    return {"contract_type": meta.get("contract_type"), "parties": meta.get("parties"),
            "counts": dict(Counter(f["status"] for f in issues)), "findings": issues}


def render_markdown(report: dict) -> str:
    L = [f"# Contract review: {report['contract_type']}", "",
         "_AI-assisted draft for lawyer review. Not legal advice._", "",
         f"Status counts: {report['counts']}", ""]
    for f in report["findings"]:
        where = f"Clause {f['clause_id'][1:]} ({f['clause_heading']})" if f["clause_id"] else "Whole contract"
        tag = "DISPUTED" if f["status"] == "disputed" else f["severity"].upper()
        L += [f"## [{tag}] {f['issue']}", f"**{where}**  |  confidence: {f['confidence']}", "",
              f["explanation"], "", f"**Suggested fix:** {f['suggested_fix']}", ""]
        if f["citations"]:
            L.append("**Sources:** " + "; ".join(c["ref"] for c in f["citations"]))
        if f.get("unverified_citations"):
            L.append("**Unverified references (quote not found in source; not relied on):** "
                     + "; ".join(c["ref"] for c in f["unverified_citations"]))
        L.append(f"**Review status:** {STATUS_TEXT.get(f['status'], f['status'])}")
        if f.get("overstated") and f["status"] != "disputed":
            L.append("**Warning:** the reviewer judged this explanation overstated. Treat the legal claim with caution.")
        if f.get("reviewer_note"):
            L.append(f"**Reviewer note:** {f['reviewer_note']}")
        if f.get("dropped_citations"):
            L.append("**Removed as irrelevant:** " + "; ".join(c["ref"] for c in f["dropped_citations"]))
        L.append("")
    return "\n".join(L)
