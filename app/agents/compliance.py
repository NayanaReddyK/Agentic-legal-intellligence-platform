"""Compliance Agent: screens Indian corporate agreements against a structured rule library."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.core.cache import cached_ask
from app.core.jsonutil import extract_json

DEFAULT_RULES_PATH = Path(__file__).resolve().parents[2] / "corpus" / "compliance_rules.json"

SYSTEM = (
    "You are an Indian corporate-law compliance screener assisting a qualified lawyer. "
    "Evaluate each applicable compliance rule strictly against the supplied document text. "
    "Never guess missing facts: if the text is silent or ambiguous on a required fact, return "
    "'cannot_determine'. For 'compliant' or 'non_compliant', copy an exact short quote from the "
    "document if present, or leave evidence_quote empty when absent. Reply with JSON only."
)

_COMPANY_RE = re.compile(
    r"\b(?:pvt\.?\s*ltd\.?|private\s+limited|public\s+limited|limited|llp|cin\s*:|companies\s+act)\b",
    re.IGNORECASE,
)
_FOREIGN_RE = re.compile(
    r"\b(?:delaware|singapore|united\s+states|u\.s\.a\.?|uk|united\s+kingdom|london|"
    r"dubai|uae|mauritius|cayman|usd|eur|gbp|sgd|foreign\s+company|non-resident|fema)\b",
    re.IGNORECASE,
)
_INDIA_LAW_RE = re.compile(r"\b(?:laws?\s+of\s+india|indian\s+law)\b", re.IGNORECASE)
_FINANCIAL_RE = re.compile(
    r"(?:rs\.?|inr|₹|\$|usd)\s*[\d,]+|\b(?:crore|lakh|consideration|fees?|indemnity|guarantee|loan)\b",
    re.IGNORECASE,
)
_LOAN_GUARANTEE_RE = re.compile(
    r"\b(?:inter-corporate\s+loan|corporate\s+guarantee|surety|pledge\s+of\s+shares|"
    r"subscription\s+to\s+shares|debentures|section\s+185|section\s+186)\b",
    re.IGNORECASE,
)
_RPT_RE = re.compile(
    r"\b(?:related\s+party|affiliate|subsidiary|holding\s+company|associate\s+company|"
    r"director|promoter|key\s+managerial\s+personnel|kmp|section\s+188|arm'?s\s+length)\b",
    re.IGNORECASE,
)
_PERSONAL_DATA_RE = re.compile(
    r"\b(?:personal\s+data|personal\s+information|data\s+fiduciary|data\s+processor|"
    r"data\s+principal|dpdp|sensitive\s+personal|privacy\s+policy|gdpr)\b",
    re.IGNORECASE,
)
_SIGNATORY_DESIGNATION_RE = re.compile(
    r"\b(?:authorised\s+signatory|authorized\s+signatory|managing\s+director|"
    r"director|chief\s+executive|ceo|cfo|company\s+secretary|designation\s*:)\b",
    re.IGNORECASE,
)
_SIGNATURE_BLOCK_RE = re.compile(
    r"\b(?:in\s+witness\s+whereof|signed\s+and\s+delivered|for\s+and\s+on\s+behalf\s+of|"
    r"authorised\s+signatory|authorized\s+signatory|signature\s*:)\b",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"\b(?:effective\s+date|dated\s+this|\d{1,2}(?:st|nd|rd|th)?\s+"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"
    r"\s+\d{4}|\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)
_STAMP_RE = re.compile(r"\b(?:stamp\s+duty|stamped|e-stamp|franking|stamp\s+act)\b", re.IGNORECASE)
_GOV_FORUM_RE = re.compile(
    r"\b(?:governing\s+law|governed\s+by|exclusive\s+jurisdiction|arbitration|seat\s+of\s+arbitration)\b",
    re.IGNORECASE,
)
_CONF_RE = re.compile(r"\bconfidential(?:ity)?\b", re.IGNORECASE)


def load_rules(path: Path | str = DEFAULT_RULES_PATH) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(data.get("rules") or [])


def extract_fact_profile(
    metadata: dict[str, Any],
    clauses: list[dict[str, Any]],
    full_text: str,
) -> dict[str, Any]:
    """Build a deterministic fact profile from extracted metadata and document text."""
    text = full_text or "\n".join(c.get("text", "") for c in clauses)
    gov_law = str(metadata.get("governing_law") or "")
    parties = metadata.get("parties") or []
    party_blob = " ".join(str(p.get("name", "")) for p in parties if isinstance(p, dict))
    combined = f"{party_blob}\n{text}"

    governing_law_india: bool | None = None
    if _INDIA_LAW_RE.search(gov_law) or _INDIA_LAW_RE.search(text):
        governing_law_india = True
    elif gov_law.strip():
        governing_law_india = False

    return {
        "document_type": str(metadata.get("contract_type") or "commercial_agreement"),
        "is_agreement": True,
        "has_company_party": bool(_COMPANY_RE.search(combined)),
        "has_foreign_party": bool(_FOREIGN_RE.search(combined)),
        "governing_law_india": governing_law_india,
        "has_material_financial_commitment": bool(_FINANCIAL_RE.search(text)),
        "involves_loan_guarantee_or_investment": bool(_LOAN_GUARANTEE_RE.search(text)),
        "possible_related_party": bool(_RPT_RE.search(text)),
        "involves_personal_data": bool(_PERSONAL_DATA_RE.search(text)),
        "has_effective_date": bool(metadata.get("effective_date") or metadata.get("agreement_date")),
    }


def _eval_condition(cond: dict[str, Any], facts: dict[str, Any]) -> str:
    fact_name = cond.get("fact", "")
    val = facts.get(fact_name)
    if val is None:
        return "cannot_determine"
    if "eq" in cond:
        return "applicable" if val == cond["eq"] else "not_applicable"
    if "in" in cond:
        return "applicable" if val in cond["in"] else "not_applicable"
    if "gt" in cond:
        return "applicable" if isinstance(val, (int, float)) and val > cond["gt"] else "not_applicable"
    if "lt" in cond:
        return "applicable" if isinstance(val, (int, float)) and val < cond["lt"] else "not_applicable"
    return "cannot_determine"


def evaluate_applicability(applies_if: dict[str, Any], facts: dict[str, Any]) -> str:
    """Deterministically evaluate rule applicability ('applicable' | 'not_applicable' | 'cannot_determine')."""
    if "all" in applies_if:
        statuses = [_eval_condition(c, facts) for c in applies_if["all"]]
        if "not_applicable" in statuses:
            return "not_applicable"
        if "cannot_determine" in statuses:
            return "cannot_determine"
        return "applicable"
    if "any" in applies_if:
        statuses = [_eval_condition(c, facts) for c in applies_if["any"]]
        if "applicable" in statuses:
            return "applicable"
        if "cannot_determine" in statuses:
            return "cannot_determine"
        return "not_applicable"
    return "applicable"


def _det_check(name: str, metadata: dict[str, Any], text: str) -> tuple[str, str]:
    if name == "has_signatory_designation":
        m = _SIGNATORY_DESIGNATION_RE.search(text)
        return ("compliant", m.group(0)) if m else ("non_compliant", "")
    if name == "has_effective_or_agreement_date":
        if metadata.get("effective_date") or metadata.get("agreement_date"):
            return ("compliant", str(metadata.get("effective_date") or metadata.get("agreement_date")))
        m = _DATE_RE.search(text)
        return ("compliant", m.group(0)) if m else ("non_compliant", "")
    if name == "mentions_stamp_duty":
        m = _STAMP_RE.search(text)
        return ("compliant", m.group(0)) if m else ("non_compliant", "")
    if name == "has_signature_block":
        m = _SIGNATURE_BLOCK_RE.search(text)
        return ("compliant", m.group(0)) if m else ("non_compliant", "")
    if name == "has_governing_law_and_forum":
        m = _GOV_FORUM_RE.search(text)
        return ("compliant", m.group(0)) if m else ("non_compliant", "")
    if name == "has_confidentiality_clause":
        m = _CONF_RE.search(text)
        return ("compliant", m.group(0)) if m else ("non_compliant", "")
    return ("cannot_determine", "")


def _run_model_checks(
    rules_todo: list[dict[str, Any]],
    text: str,
) -> dict[str, dict[str, str]]:
    if not rules_todo:
        return {}
    questions = "\n".join(
        f"- {r['rule_id']} ({r['name']}): {r['check'].get('model_question', '')}"
        for r in rules_todo
    )
    prompt = f"""Screen this Indian corporate/commercial document against each rule below.

RULES TO CHECK:
{questions}

DOCUMENT EXCERPT:
{text[:9000]}

Return a JSON array with one object per rule_id:
[{{"rule_id": str, "status": "compliant"|"non_compliant"|"cannot_determine", "evidence_quote": str, "explanation": str}}]"""
    try:
        raw = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=2500))
        if isinstance(raw, list):
            return {str(item.get("rule_id")): item for item in raw if isinstance(item, dict)}
    except Exception:
        pass
    return {}


def check_compliance(
    metadata: dict[str, Any],
    clauses: list[dict[str, Any]],
    full_text: str = "",
    *,
    rules_path: Path | str = DEFAULT_RULES_PATH,
) -> dict[str, Any]:
    """Run the 6-step Compliance screening pipeline and return structured results + findings."""
    text = full_text or "\n\n".join(c.get("text", "") for c in clauses)
    facts = extract_fact_profile(metadata, clauses, text)
    rules = load_rules(rules_path)

    results: list[dict[str, Any]] = []
    model_queue: list[dict[str, Any]] = []
    det_cache: dict[str, tuple[str, str]] = {}

    for rule in rules:
        rid = rule["rule_id"]
        app_status = evaluate_applicability(rule.get("applies_if") or {}, facts)
        if app_status == "not_applicable":
            results.append({
                "rule_id": rid,
                "name": rule["name"],
                "category": rule.get("category", ""),
                "status": "not_applicable",
                "severity": rule.get("severity", "medium"),
                "source": rule.get("source") or {},
                "evidence_quote": "",
                "explanation": "Rule conditions did not match the document's fact profile.",
                "remediation": "",
                "owner": rule.get("owner", "Legal"),
            })
            continue
        if app_status == "cannot_determine":
            results.append({
                "rule_id": rid,
                "name": rule["name"],
                "category": rule.get("category", ""),
                "status": "cannot_determine",
                "severity": rule.get("severity", "medium"),
                "source": rule.get("source") or {},
                "evidence_quote": "",
                "explanation": "A required applicability fact is missing from the document; human confirmation needed.",
                "remediation": rule.get("remediation", ""),
                "owner": rule.get("owner", "Legal"),
            })
            continue

        check_cfg = rule.get("check") or {}
        ctype = check_cfg.get("type", "model")
        det_key = check_cfg.get("deterministic")
        if det_key:
            det_cache[rid] = _det_check(det_key, metadata, text)
        if ctype == "deterministic":
            st, quote = det_cache.get(rid, ("cannot_determine", ""))
            results.append({
                "rule_id": rid,
                "name": rule["name"],
                "category": rule.get("category", ""),
                "status": st,
                "severity": rule.get("severity", "medium"),
                "source": rule.get("source") or {},
                "evidence_quote": quote,
                "explanation": (
                    f"Matched deterministic check ({det_key})."
                    if st == "compliant"
                    else f"Did not satisfy deterministic check ({det_key})."
                ),
                "remediation": "" if st == "compliant" else rule.get("remediation", ""),
                "owner": rule.get("owner", "Legal"),
            })
        else:
            model_queue.append(rule)

    model_outcomes = _run_model_checks(model_queue, text)
    for rule in model_queue:
        rid = rule["rule_id"]
        outcome = model_outcomes.get(rid) or {}
        st = outcome.get("status")
        if st not in {"compliant", "non_compliant", "cannot_determine"}:
            # Fall back to deterministic signal if available, else cannot_determine
            det_st, det_q = det_cache.get(rid, ("cannot_determine", ""))
            st = det_st if det_st == "compliant" else "cannot_determine"
            quote = det_q
            expl = "Model check unavailable or inconclusive; human verification required."
        else:
            quote = str(outcome.get("evidence_quote") or "")
            expl = str(outcome.get("explanation") or "")

        results.append({
            "rule_id": rid,
            "name": rule["name"],
            "category": rule.get("category", ""),
            "status": st,
            "severity": rule.get("severity", "medium"),
            "source": rule.get("source") or {},
            "evidence_quote": quote,
            "explanation": expl,
            "remediation": "" if st == "compliant" else rule.get("remediation", ""),
            "owner": rule.get("owner", "Legal"),
        })

    findings: list[dict[str, Any]] = []
    checklist: list[dict[str, Any]] = []
    for r in results:
        if r["status"] in {"non_compliant", "cannot_determine"}:
            src = r["source"]
            ref_label = f"{src.get('ref', r['rule_id'])} (v{src.get('version', '1')})"
            basis = "statutory" if "statute" in str(src.get("type", "")) else "policy"
            findings.append({
                "clause_id": None,
                "clause_heading": f"{r['category']} — {r['rule_id']}",
                "type": "compliance",
                "basis": basis,
                "severity": r["severity"],
                "issue": f"[{r['status'].replace('_', ' ').title()}] {r['name']}",
                "explanation": r["explanation"],
                "suggested_fix": r["remediation"],
                "evidence": {
                    "rule_id": r["rule_id"],
                    "compliance_status": r["status"],
                    "quote": r["evidence_quote"],
                },
                "citations": [{"ref": ref_label, "act": src.get("ref", ""), "section": r["rule_id"]}],
                "status": "pending",
            })
            checklist.append({
                "rule_id": r["rule_id"],
                "status": r["status"],
                "action": r["remediation"],
                "owner": r["owner"],
                "severity": r["severity"],
            })

    return {
        "disclaimer": "Compliance screening only; does not certify legal compliance.",
        "fact_profile": facts,
        "results": results,
        "checklist": checklist,
        "findings": findings,
    }
