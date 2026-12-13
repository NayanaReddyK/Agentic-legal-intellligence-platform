import re
from app.core.cache import cached_ask
from app.core.jsonutil import extract_json
from app.rag.retrieve import gather_sources

# clause types worth a legal check, and the sections we always put in front of the model
PINNED = {
    "non_compete": [("Indian Contract Act", "27")],
    "penalty_liquidated_damages": [("Indian Contract Act", "74")],
    "indemnity": [("Indian Contract Act", "124"), ("Indian Contract Act", "125")],
    "arbitration": [("Arbitration and Conciliation Act", "7"),
                    ("Arbitration and Conciliation Act", "10"),
                    ("Arbitration and Conciliation Act", "11"),
                    ("Arbitration and Conciliation Act", "12"),
                    ("Arbitration and Conciliation Act", "20")],
    "termination": [],
}

MISSING_FINDINGS = {
    "governing_law": ("No governing law or jurisdiction clause. Add one naming Indian law and a court or arbitral seat.", "medium"),
    "confidentiality": ("No confidentiality clause. Add obligations covering business information, with exceptions and a survival period.", "medium"),
}

SYSTEM = (
    "You are a legal risk reviewer for Indian startup contracts, assisting a lawyer. "
    "Read the clause itself first: look for terms that are one-sided, uncapped, open-ended, missing a notice "
    "period, procedure, seat or limit, or unusually harsh. "
    "Then use the numbered statute sources to say whether the law addresses the problem. "
    "Rules: cite sources only by id (S1, S2...). Do not invent sections or case law. "
    "Do not describe facts the clause does not state. "
    "Do not say a clause is void or unenforceable unless a source says so. "
    "Do not add legal tests that are not in the sources. "
    "Cite a source only if its words apply to the clause; otherwise cite nothing. "
    "If a clause is risky or one-sided but no source addresses it, still report it: "
    "has_issue true, basis 'commercial', source_ids empty. "
    "Reply with JSON only."
)


RISK_SYSTEM = (
    "You are a legal risk triage assistant for Indian startup contracts, assisting a lawyer. "
    "Decide from the clause text alone, before any legal research, whether each clause needs a legal check: "
    "terms that are one-sided, uncapped, open-ended, missing a notice period, procedure, seat or limit, "
    "or unusually harsh. Do not cite law. Reply with JSON only."
)


def triage_clauses(clauses: list[dict], user_party: str | None = None) -> list[dict]:
    """Risk flag for every clause type worth a legal check, decided before any retrieval.

    One model call covers all candidate clauses. If the call fails, every candidate is flagged so
    research still runs (fail open toward checking, never toward silently skipping)."""
    candidates = [c for c in clauses if (c.get("analysis") or {}).get("type") in PINNED]
    if not candidates:
        return []
    party_line = f"Represented party: {user_party.strip()} (assess risk from this party's perspective).\n\n" \
        if user_party and user_party.strip() else ""
    blocks = "\n\n".join(f"CLAUSE {c['id']} ({c['heading']}, type {c['analysis']['type']}):\n{c['text'][:1200]}"
                         for c in candidates)
    prompt = f"""{party_line}For each clause, decide whether it carries legal or commercial risk that a lawyer should check.

Return a JSON list: [{{"clause_id": str, "flagged": true|false, "severity": "high"|"medium"|"low"|"none",
"reason": "max 25 words naming the problem, or why the clause looks balanced"}}]

{blocks}"""
    try:
        out = extract_json(cached_ask(prompt, system=RISK_SYSTEM, max_tokens=3000))
        by_id = {o.get("clause_id"): o for o in out if isinstance(o, dict)}
        error = None
    except Exception as e:
        by_id, error = {}, str(e)[:150]
    flags = []
    for c in candidates:
        o = by_id.get(c["id"])
        if error or o is None:
            flags.append({"clause_id": c["id"], "flagged": True, "severity": "medium",
                          "reason": "Risk triage unavailable; researched by default.", "triage_error": True})
        else:
            flags.append({"clause_id": c["id"], "flagged": o.get("flagged") is not False,
                          "severity": o.get("severity", "medium"), "reason": str(o.get("reason") or "")})
    return flags


def skipped_finding(clause: dict, flag: dict) -> dict:
    """A clause the risk step did not flag: no retrieval, no research call, no issue raised."""
    return {"clause_id": clause["id"], "clause_heading": clause["heading"], "type": clause["analysis"]["type"],
            "has_issue": False, "basis": "commercial", "severity": "none", "issue": "No risk flagged",
            "explanation": flag.get("reason", ""), "suggested_fix": "", "confidence": "medium",
            "citations": [], "retrieved": [], "research_skipped": True, "risk_flag": flag}


def research_flagged(clauses: list[dict], flags: list[dict], user_party: str | None = None) -> list[dict]:
    """Run statute retrieval and the research call only for clauses the risk step flagged."""
    by_id = {c["id"]: c for c in clauses}
    findings = []
    for flag in flags:
        clause = by_id.get(flag["clause_id"])
        if clause is None:
            continue
        if not flag.get("flagged"):
            findings.append(skipped_finding(clause, flag))
            continue
        f = review_clause(clause, user_party=user_party)
        if f:
            findings.append({**f, "research_skipped": False, "risk_flag": flag})
    return findings


def missing_clause_findings(missing: list[str]) -> list[dict]:
    findings = []
    for m in missing:
        if m in MISSING_FINDINGS:
            text, sev = MISSING_FINDINGS[m]
            findings.append({"clause_id": None, "clause_heading": "(missing)", "type": f"missing_{m}",
                             "has_issue": True, "severity": sev, "issue": f"Missing {m.replace('_', ' ')} clause",
                             "explanation": text, "suggested_fix": text, "confidence": "high",
                             "citations": [], "retrieved": []})
    return findings


def review_clause(clause: dict, user_party: str | None = None) -> dict | None:
    ctype = clause["analysis"]["type"]
    if ctype not in PINNED:
        return None
    k = 1 if PINNED[ctype] else 3          # pinned types already have the right sections; keep search noise low
    sources = gather_sources(f"{ctype.replace('_', ' ')} {clause['text'][:400]}", PINNED[ctype], k_semantic=k)
    src_text = "\n\n".join(
        f"[{s['id']}] {s['act']} {s['year']}, s.{s['section']} ({s['title']})\n{s['text']}" for s in sources)
    party_line = f"\nRepresented party: {user_party.strip()} (assess risk from this party's perspective).\n" if user_party and user_party.strip() else ""
    guidance = f"\n{clause['critic_guidance']}\n" if clause.get("critic_guidance") else ""
    prompt = f"""Review this contract clause for legal risk under Indian law.{party_line}{guidance}

CLAUSE {clause['id']} ({clause['heading']}):
{clause['text'][:1500]}

STATUTE SOURCES:
{src_text}

Return JSON:
{{"has_issue": true|false,
  "basis": "statutory"|"commercial",
  "severity": "high"|"medium"|"low"|"none",
  "issue": "short title naming the actual problem in the clause",
  "explanation": "max 60 words, plain language, mention the exact problem in the clause",
  "source_ids": ["S1"],
  "supporting_quote": "words copied exactly from ONE source that support your claim, or empty",
  "suggested_fix": "max 40 words",
  "confidence": "high"|"medium"|"low"}}"""
    finding = {"clause_id": clause["id"], "clause_heading": clause["heading"], "type": ctype}
    try:
        out = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=3000))
    except Exception as e:
        return {**finding, "has_issue": None, "severity": "none", "issue": "Review failed",
                "explanation": str(e)[:200], "citations": [], "suggested_fix": "", "confidence": "low"}
    by_id = {s["id"]: s for s in sources}

    def deref(text: str) -> str:           # turn "(S3)" in the model's prose into "Indian Contract Act s.224"
        return re.sub(r"\bS\d+\b",
                      lambda m: f"{by_id[m.group(0)]['act']} s.{by_id[m.group(0)]['section']}" if m.group(0) in by_id else m.group(0),
                      text or "")

    ids = [i for i in (out.get("source_ids") or []) if i in by_id]       # drop made-up source ids
    finding.update({
        "has_issue": bool(out.get("has_issue")),
        "basis": out.get("basis", "commercial"),
        "severity": out.get("severity", "none"),
        "issue": deref(out.get("issue", "")),
        "explanation": deref(out.get("explanation", "")),
        "suggested_fix": deref(out.get("suggested_fix", "")),
        "confidence": out.get("confidence", "low"),
        "supporting_quote": out.get("supporting_quote", ""),
        "evidence": {f"{s['act']} s.{s['section']}": s["text"] for s in sources},
        "citations": [{"act": by_id[i]["act"], "section": by_id[i]["section"],
                       "title": by_id[i]["title"], "ref": f"{by_id[i]['act']} s.{by_id[i]['section']}"}
                      for i in ids],
        "retrieved": [f"{s['act']} s.{s['section']}" for s in sources],
    })
    return finding


def extract_obligations_register(clauses: list[dict]) -> list[dict]:
    """Build a structured obligations register (clause, summary, obligations, amounts, periods)."""
    register: list[dict] = []
    for c in clauses:
        analysis = c.get("analysis") or {}
        obligations = analysis.get("obligations") or []
        amounts = analysis.get("amounts") or []
        periods = analysis.get("periods") or []
        if obligations or amounts or periods:
            register.append({
                "clause_id": c.get("id"),
                "clause_heading": c.get("heading", ""),
                "clause_type": analysis.get("type", "other"),
                "obligations": obligations,
                "amounts": amounts,
                "periods": periods,
            })
    return register


def review_contract(clauses: list[dict], missing: list[str], user_party: str | None = None) -> list[dict]:
    flags = triage_clauses(clauses, user_party=user_party)
    return research_flagged(clauses, flags, user_party=user_party) + missing_clause_findings(missing)