"""Legal Drafting Agent: template-first document drafts and finding-linked clause redlines."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

from app.core.cache import cached_ask
from app.core.jsonutil import extract_json

DEFAULT_TEMPLATES_PATH = Path(__file__).resolve().parents[2] / "corpus" / "drafting_templates.json"

REDLINE_SYSTEM = (
    "You are an Indian corporate legal drafting assistant helping a qualified lawyer. "
    "Rewrite ONLY the flagged clause to resolve the issue while preserving existing defined "
    "terms, party labels, and clause numbering. Do not invent facts; use [●] for any missing "
    "factual detail. Reply with JSON only: {\"proposed_clause\": str, \"reason\": str}."
)

class RedlineRefused(ValueError):
    """The finding has not passed citation verification, so no redraft is produced."""


_CLAUSE_TYPE_TO_LIB = {
    "indemnity": "INDEMNITY",
    "confidentiality": "CONF-OBLIG",
    "termination": "TERM",
    "governing_law": "GOV-LAW",
    "arbitration": "ARBITRATION",
}


def load_drafting_library(path: Path | str = DEFAULT_TEMPLATES_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def list_templates(path: Path | str = DEFAULT_TEMPLATES_PATH) -> list[dict[str, Any]]:
    lib = load_drafting_library(path)
    return [
        {
            "template_id": t["template_id"],
            "title": t["title"],
            "version": t["version"],
            "slots": t.get("slots") or [],
            "clauses": t.get("clauses") or [],
        }
        for t in (lib.get("templates") or {}).values()
    ]


def _fill_slots(text: str, slots: dict[str, Any], unfilled: set[str]) -> str:
    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        val = slots.get(key)
        if val is None or not str(val).strip():
            unfilled.add(key)
            return f"[●: {key}]"
        return str(val).strip()

    return re.sub(r"\{\{([a-zA-Z0-9_]+)\}\}", _sub, text)


def generate_document_draft(
    template_id: str,
    slots: dict[str, Any],
    *,
    position: str = "preferred",
    include_optional: list[str] | None = None,
    path: Path | str = DEFAULT_TEMPLATES_PATH,
) -> dict[str, Any]:
    """Assemble a template-first draft document with explicit [●] placeholders for missing facts."""
    lib = load_drafting_library(path)
    templates = lib.get("templates") or {}
    if template_id not in templates:
        raise ValueError(f"Unknown template_id: {template_id}")
    tpl = templates[template_id]
    clause_lib = lib.get("clauses") or {}
    pos_key = position if position in {"preferred", "fallback"} else "preferred"
    opt_set = set(include_optional or [])

    unfilled: set[str] = set()
    for s in tpl.get("slots") or []:
        if s not in slots or not str(slots.get(s) or "").strip():
            unfilled.add(s)

    lines = [
        f"# {tpl['title']}",
        "",
        "> **DRAFT: for lawyer review** — Generated from template "
        f"`{tpl['template_id']}` v{tpl['version']} ({pos_key} position). Not for execution or filing without lawyer approval.",
        "",
    ]

    if template_id == "LEGAL-NOTICE-01":
        body = (
            f"**Date:** {_fill_slots('{{effective_date}}', slots, unfilled)}\n\n"
            f"**From:** {_fill_slots('{{sender_name}}', slots, unfilled)}, {_fill_slots('{{sender_address}}', slots, unfilled)}\n\n"
            f"**To:** {_fill_slots('{{recipient_name}}', slots, unfilled)}, {_fill_slots('{{recipient_address}}', slots, unfilled)}\n\n"
            f"**Subject:** Legal Notice under {_fill_slots('{{agreement_reference}}', slots, unfilled)}\n\n"
            f"1. **Facts:** {_fill_slots('{{breach_facts}}', slots, unfilled)}\n\n"
            f"2. **Demand and Cure Period:** You are hereby called upon to {_fill_slots('{{demand_action}}', slots, unfilled)} "
            f"within {_fill_slots('{{cure_days}}', slots, unfilled)} days of receipt of this notice.\n\n"
            "3. **Reservation of Rights:** This notice is issued without prejudice to all rights and remedies available under contract and Indian law."
        )
        lines.append(body)
    else:
        preamble = (
            f"This **{tpl['title']}** is entered into on {_fill_slots('{{effective_date}}', slots, unfilled)} "
            f"between **{_fill_slots('{{party_a_name}}', slots, unfilled)}** ({_fill_slots('{{party_a_address}}', slots, unfilled)}) "
            f"and **{_fill_slots('{{party_b_name}}', slots, unfilled)}** ({_fill_slots('{{party_b_address}}', slots, unfilled)})."
        )
        lines.extend([preamble, ""])
        clause_num = 1
        for ref in tpl.get("clauses") or []:
            cid = ref["id"]
            if not ref.get("required", True) and cid not in opt_set:
                continue
            cdef = clause_lib.get(cid)
            if not cdef:
                continue
            raw_text = (cdef.get("positions") or {}).get(pos_key) or ""
            filled = _fill_slots(raw_text, slots, unfilled)
            lines.extend([f"## {clause_num}. {cdef['heading']}", "", filled, ""])
            clause_num += 1

        lines.extend([
            "## Signatures",
            "",
            f"- For **{_fill_slots('{{party_a_name}}', slots, unfilled)}**: ______________________",
            f"- For **{_fill_slots('{{party_b_name}}', slots, unfilled)}**: ______________________",
        ])

    draft_md = "\n".join(lines)
    return {
        "template_id": tpl["template_id"],
        "template_version": tpl["version"],
        "position": pos_key,
        "draft_md": draft_md,
        "unfilled_slots": sorted(unfilled),
        "consistency_passed": len(unfilled) == 0,
    }


_LEGACY_SIGNATORY_PLACEHOLDER = re.compile(r"[ \t]*\(Name & Designation: \[●: signatory_[a-z]\]\)")


def export_draft_docx(title: str, draft_md: str) -> bytes:
    """Render a draft markdown document into a DOCX file marked DRAFT for lawyer review."""
    from docx import Document

    # Drafts saved before the signatory placeholder was dropped from templates still contain it.
    draft_md = _LEGACY_SIGNATORY_PLACEHOLDER.sub("", draft_md)
    doc = Document()
    doc.add_heading(f"DRAFT: for lawyer review — {title}", level=1)
    for block in draft_md.split("\n\n"):
        text = block.strip()
        if not text:
            continue
        if text.startswith("## "):
            doc.add_heading(text[3:].strip(), level=2)
        elif text.startswith("# "):
            continue
        else:
            for line in text.split("\n"):
                _add_markdown_paragraph(doc, line.strip())
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _add_markdown_paragraph(doc: Any, line: str) -> None:
    """Add one line of draft markdown, rendering **bold** and dropping list/quote/code markers."""
    if not line:
        return
    style = None
    if line.startswith(("- ", "* ")):
        line, style = line[2:], "List Bullet"
    elif line.startswith("> "):
        line = line[2:]
    para = doc.add_paragraph(style=style)
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", line.replace("`", ""))):
        if part:
            para.add_run(part).bold = i % 2 == 1


MAX_CRITIC_RETRIES = 2
NEEDS_HUMAN_REVIEW = "needs_human_review"


def drafting_refs(citations: list[dict[str, Any]] | None) -> list[str]:
    """Citations allowed into a redraft: the reviewer said they support the claim and the verifier did not reject them."""
    return [
        c["ref"] for c in (citations or [])
        if isinstance(c, dict) and c.get("ref") and c.get("verdict") == "supports" and c.get("verifier_passed") is not False
    ]


def propose_redraft(
    *,
    original_clause: str,
    finding_issue: str,
    suggested_fix: str,
    verified_refs: list[str],
    clause_id: str = "C1",
    clause_heading: str = "Clause",
    clause_type: str = "",
    position: str = "preferred",
    user_party: str | None = None,
    previous_draft: str | None = None,
    critic_feedback: str | None = None,
    attempt: int = 1,
    path: Path | str = DEFAULT_TEMPLATES_PATH,
) -> dict[str, str]:
    """One drafting call. On a retry it sees the rejected draft and the critic's objection."""
    lib = load_drafting_library(path)
    lib_id = _CLAUSE_TYPE_TO_LIB.get(clause_type)
    vetted = ""
    if lib_id and lib_id in (lib.get("clauses") or {}):
        positions = (lib["clauses"][lib_id].get("positions") or {})
        vetted = positions.get(position) or positions.get("preferred") or ""

    party_note = f"\nRepresented party: {user_party}" if user_party else ""
    vetted_note = f"\nVetted {position} reference wording:\n{vetted}" if vetted else ""
    basis_note = f"\nVerified legal basis: {'; '.join(verified_refs)}" if verified_refs else ""
    # The attempt number keeps a retry with repeated feedback from replaying a cached rejected draft.
    retry_note = (
        f"\n\nATTEMPT {attempt} OF {1 + MAX_CRITIC_RETRIES}. YOUR PREVIOUS DRAFT WAS REJECTED BY THE CRITIC.\n"
        f"Rejected draft:\n{previous_draft[:2500]}\n"
        f"Critic objection: {critic_feedback}"
        if previous_draft and critic_feedback else ""
    )
    prompt = (
        f"FLAGGED ISSUE: {finding_issue}\n"
        f"SUGGESTED FIX: {suggested_fix}{basis_note}{party_note}{vetted_note}\n\n"
        f"ORIGINAL CLAUSE ({clause_id} — {clause_heading}):\n{original_clause[:2500]}{retry_note}\n\n"
        "Rewrite this clause to fix the issue while keeping defined terms and numbering."
    )
    # gpt-oss models spend tokens on reasoning before the JSON, so a small budget returns nothing.
    out = extract_json(cached_ask(prompt, system=REDLINE_SYSTEM, max_tokens=3000))
    return {
        "proposed_clause": str(out.get("proposed_clause") or original_clause).strip(),
        "reason": str(out.get("reason") or suggested_fix).strip(),
    }


CRITIC_GUIDANCE = (
    "This clause is a REDRAFT written to fix a flagged problem. Judge whether the redraft as written is lawful "
    "and resolves the problem. Set has_issue false when it does. Do not flag it merely because a clause of "
    "this type exists."
)

CRITIC_GUIDANCE_BY_TYPE = {
    "non_compete": (
        "Indian Contract Act s.27 voids a restraint of trade that operates after the agreement or employment "
        "ends, except the sale-of-goodwill exception. These are lawful and must not be flagged under s.27: "
        "a restraint that applies only during the term of employment or engagement, confidentiality obligations "
        "(during or after the term), and non-solicitation obligations during the term. If the redraft has no "
        "post-term restraint of trade, or only these lawful obligations, set has_issue false."
    ),
}


def critique_redraft(
    proposed_clause: str,
    *,
    clause_id: str,
    clause_heading: str,
    clause_type: str,
    user_party: str | None = None,
) -> dict[str, Any]:
    """Critic: re-run the clause risk review on the redraft. passed is None when no critic exists for the type."""
    from app.agents.contractreview import PINNED, review_clause

    if clause_type not in PINNED:
        return {"passed": None, "note": "No critic check exists for this clause type."}
    guidance = " ".join(filter(None, [CRITIC_GUIDANCE, CRITIC_GUIDANCE_BY_TYPE.get(clause_type)]))
    check = review_clause(
        {"id": clause_id, "heading": clause_heading, "text": proposed_clause, "analysis": {"type": clause_type},
         "critic_guidance": guidance},
        user_party=user_party,
    )
    if not check or check.get("has_issue") is False:
        return {"passed": True, "note": ""}
    if check.get("has_issue") is None:
        return {"passed": False, "note": f"Critic check could not run: {check.get('explanation', '')}"}
    return {"passed": False, "note": f"{check.get('issue', '')}. {check.get('suggested_fix', '')}".strip()}


def new_redraft_state() -> dict[str, Any]:
    return {"outcome": "pending", "proposed_clause": None, "reason": "", "critic_rounds": 0,
            "critic_retries": 0, "critic_notes": [], "candidate": None, "previous_draft": None}


def apply_critic_verdict(rd: dict[str, Any], verdict: dict[str, Any]) -> dict[str, Any]:
    """Advance one redraft after a critic check: accept, retry (at most MAX_CRITIC_RETRIES), or withhold."""
    candidate = rd.pop("candidate", None) or {}
    rd["candidate"] = None
    rd["critic_rounds"] += 1
    if verdict.get("note"):
        rd["critic_notes"].append(verdict["note"])
    if verdict.get("passed") is not False:
        rd["outcome"] = "accepted" if verdict.get("passed") else "unchecked"
        rd["proposed_clause"], rd["reason"] = candidate.get("proposed_clause"), candidate.get("reason", "")
        rd["previous_draft"] = None
    elif rd["critic_retries"] < MAX_CRITIC_RETRIES:
        rd["critic_retries"] += 1
        rd["previous_draft"] = candidate.get("proposed_clause")
    else:
        # A redraft the critic still rejects is never shown as the result.
        rd["outcome"] = NEEDS_HUMAN_REVIEW
        rd["proposed_clause"], rd["reason"], rd["previous_draft"] = None, "", None
    return rd


def draft_clause_redline(
    *,
    original_clause: str,
    finding_issue: str,
    suggested_fix: str,
    finding_status: str,
    citations: list[dict[str, Any]] | None = None,
    clause_id: str = "C1",
    clause_heading: str = "Clause",
    clause_type: str = "",
    position: str = "preferred",
    user_party: str | None = None,
    path: Path | str = DEFAULT_TEMPLATES_PATH,
) -> dict[str, Any]:
    """Generate a finding-linked clause redline, checked by the critic with up to 2 retries.

    Only findings whose evidence validation status is ``verified`` are redrafted, and only
    citations that passed verification are given to the model. If the critic still rejects the
    third draft, no proposed clause is returned and the status is ``needs_human_review``.
    """
    if finding_status != "verified":
        shown = finding_status or "not validated"
        raise RedlineRefused(
            f"Redraft refused: this finding's citations have not been verified (status: {shown}). "
            "Only findings whose cited statute supports the issue and whose quote was found in the "
            "source can be redrafted. A lawyer should review this finding directly."
        )
    refs = drafting_refs(citations)
    rd = new_redraft_state()
    while rd["outcome"] == "pending":
        critic_feedback = rd["critic_notes"][-1] if rd["previous_draft"] and rd["critic_notes"] else None
        rd["candidate"] = propose_redraft(
            original_clause=original_clause, finding_issue=finding_issue, suggested_fix=suggested_fix,
            verified_refs=refs, clause_id=clause_id, clause_heading=clause_heading, clause_type=clause_type,
            position=position, user_party=user_party, previous_draft=rd["previous_draft"],
            critic_feedback=critic_feedback, attempt=rd["critic_retries"] + 1, path=path,
        )
        verdict = critique_redraft(rd["candidate"]["proposed_clause"], clause_id=clause_id,
                                   clause_heading=clause_heading, clause_type=clause_type, user_party=user_party)
        apply_critic_verdict(rd, verdict)
    return redraft_result(rd, clause_id=clause_id, original_clause=original_clause)


def redraft_result(rd: dict[str, Any], *, clause_id: str, original_clause: str) -> dict[str, Any]:
    withheld = rd["outcome"] == NEEDS_HUMAN_REVIEW
    return {
        "clause_id": clause_id,
        "original_clause": original_clause,
        "proposed_clause": rd["proposed_clause"],
        "reason": rd["reason"],
        "status": NEEDS_HUMAN_REVIEW if withheld else "DRAFT: for lawyer review",
        "outcome": rd["outcome"],
        "recheck_rounds": rd["critic_rounds"],
        "recheck_passed": None if rd["outcome"] == "unchecked" else rd["outcome"] == "accepted",
        "critic_retries": rd["critic_retries"],
        "critic_notes": rd["critic_notes"],
    }
