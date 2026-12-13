from app.core.cache import cached_ask
from app.core.jsonutil import extract_json
import re

SYSTEM = (
    "You are a careful legal document analyst for Indian commercial contracts. "
    "Extract only what is stated in the text. If something is not stated, use null. "
    "Reply with JSON only, no commentary."
)

CLAUSE_TYPES = [
    "definitions", "shareholding", "termination", "non_compete", "penalty_liquidated_damages",
    "indemnity", "payment", "arbitration", "governing_law", "confidentiality",
    "intellectual_property", "general_boilerplate", "other",
]


def analyse_metadata(preamble: str, full_text: str) -> dict:
    prompt = f"""Extract the following from this contract as JSON:
{{"contract_type": str, "parties": [{{"name": str, "role": str}}], "agreement_date": str|null,
  "effective_date": str|null, "governing_law": str|null, "jurisdiction": str|null}}

CONTRACT OPENING:
{preamble}

CONTRACT TEXT:
{full_text[:6000]}"""
    return extract_json(cached_ask(prompt, system=SYSTEM))


def classify_clauses(clauses: list[dict]) -> list[dict]:
    """One LLM call for all clauses (saves free-tier quota)."""
    listing = "\n\n".join(f"[{c['id']}] {c['text'][:700]}" for c in clauses)
    prompt = f"""For each clause below, return a JSON list of objects:
{{"id": str, "type": one of {CLAUSE_TYPES}, "summary": str (max 20 words),
  "obligations": [str], "amounts": [str], "periods": [str]}}

CLAUSES:
{listing}"""
    out = extract_json(cached_ask(prompt, system=SYSTEM, max_tokens=4096))
    by_id = {o["id"]: o for o in out}
    for c in clauses:
        a = by_id.get(c["id"], {"type": "other", "summary": ""})
        for k in ("obligations", "amounts", "periods"):
            a[k] = a.get(k) or []
        if a.get("type") not in CLAUSE_TYPES:
            a["type"] = "other"
        c["analysis"] = a
    return clauses


GOV_RE = re.compile(r"governed by|governing law|laws? of india|exclusive jurisdiction|jurisdiction of (?:the )?courts?|subject to the jurisdiction", re.I)
CONF_RE = re.compile(r"confidential", re.I)


def find_missing(clauses: list[dict], metadata: dict) -> list[str]:
    """Pure code, no LLM: which expected clause types are absent? Checks the text itself, not model metadata."""
    body = " ".join(c["text"] for c in clauses)
    present = {c["analysis"]["type"] for c in clauses}
    missing = []
    if "governing_law" not in present and not GOV_RE.search(body):
        missing.append("governing_law")
    if "confidentiality" not in present and not CONF_RE.search(body):
        missing.append("confidentiality")
    return missing


_CLAUSE_REF_RE = re.compile(r"\b(?:Clause|Section)\s+(\d+(?:\.\d+)?)\b", re.IGNORECASE)
_CLAUSE_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")


def find_inconsistencies(clauses: list[dict], metadata: dict) -> list[dict]:
    """Pure code, no LLM: detect broken clause cross-references, date conflicts, and party name variants."""
    inconsistencies: list[dict] = []
    known_nums: set[str] = set()
    for c in clauses:
        cid = str(c.get("id") or "")
        m = _CLAUSE_NUM_RE.search(cid)
        if m:
            known_nums.add(m.group(1))
        heading = str(c.get("heading") or "")
        hm = _CLAUSE_NUM_RE.match(heading.strip())
        if hm:
            known_nums.add(hm.group(1))

    if known_nums:
        top_nums = {n.split(".")[0] for n in known_nums}
        for c in clauses:
            text = str(c.get("text") or "")
            for ref in _CLAUSE_REF_RE.findall(text):
                top = ref.split(".")[0]
                if ref not in known_nums and top not in top_nums:
                    inconsistencies.append({
                        "type": "broken_cross_reference",
                        "clause_id": c.get("id"),
                        "detail": f"References Clause/Section {ref}, which was not found in the segmented clauses.",
                    })

    eff = str(metadata.get("effective_date") or "").strip()
    agr = str(metadata.get("agreement_date") or "").strip()
    if eff and agr and eff.casefold() != agr.casefold():
        inconsistencies.append({
            "type": "date_mismatch",
            "clause_id": None,
            "detail": f"Agreement date ({agr}) differs from Effective Date ({eff}). Confirm intended commencement.",
        })

    # Check for Private Limited / Pvt. Ltd. spelling variants of the same party root
    body = "\n".join(str(c.get("text") or "") for c in clauses)
    for party in metadata.get("parties") or []:
        if not isinstance(party, dict):
            continue
        pname = str(party.get("name") or "").strip()
        root = re.sub(r"\b(?:pvt\.?\s*ltd\.?|private\s+limited|limited|ltd\.?|inc\.?|llp)\b", "", pname, flags=re.I).strip(" ,.")
        if len(root) >= 4:
            matches = set(re.findall(rf"\b{re.escape(root)}(?:\s+(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|Inc\.?|LLP))?", body, flags=re.I))
            normed = {re.sub(r"\s+", " ", m).strip() for m in matches}
            if len(normed) > 1:
                inconsistencies.append({
                    "type": "party_name_variant",
                    "clause_id": None,
                    "detail": f"Party '{root}' appears with inconsistent suffixes/spellings: {sorted(normed)}.",
                })
    return inconsistencies