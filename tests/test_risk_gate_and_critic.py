"""Flag-then-research gating, the citation verifier before drafting, and the capped critic loop."""

from __future__ import annotations

import json

import pytest

from app.agents import contractreview, doc_analysis, drafting, legal_research, review_agent
from app.agents.supervisor import run_document_workflow

S124 = ("A contract by which one party promises to save the other from loss caused to him by the conduct "
        "of the promisor himself, or by the conduct of any other person, is called a contract of indemnity.")
QUOTE = "promises to save the other from loss caused to him"

CLAUSES = [
    {"id": "C1", "heading": "Indemnity", "text": "Vendor indemnifies Client without limit.", "analysis": {"type": "indemnity"}},
    {"id": "C2", "heading": "Termination", "text": "Either party may terminate on 30 days notice.", "analysis": {"type": "termination"}},
    {"id": "C3", "heading": "Definitions", "text": "Term means one year.", "analysis": {"type": "definitions"}},
]


def _finding(clause_id="C1", **kw):
    return {
        "clause_id": clause_id, "clause_heading": "Indemnity", "type": "indemnity", "has_issue": True,
        "basis": "statutory", "severity": "high", "issue": "Uncapped indemnity",
        "explanation": "Vendor indemnity has no cap.", "suggested_fix": "Cap at 12 months of fees.",
        "confidence": "high", "supporting_quote": QUOTE,
        "evidence": {"Indian Contract Act s.124": S124, "Indian Contract Act s.73": "Compensation for loss."},
        "citations": [
            {"act": "Indian Contract Act", "section": "124", "ref": "Indian Contract Act s.124", "verdict": "supports"},
            {"act": "Indian Contract Act", "section": "73", "ref": "Indian Contract Act s.73", "verdict": "related"},
        ],
        "retrieved": ["Indian Contract Act s.124", "Indian Contract Act s.73"],
        **kw,
    }


# ---- flag-then-research ----

def test_unflagged_clauses_skip_retrieval_and_research(monkeypatch):
    monkeypatch.setattr(contractreview, "cached_ask", lambda *a, **kw: json.dumps([
        {"clause_id": "C1", "flagged": True, "severity": "high", "reason": "Uncapped."},
        {"clause_id": "C2", "flagged": False, "severity": "none", "reason": "Mutual notice period."},
    ]))
    researched = []
    monkeypatch.setattr(contractreview, "review_clause",
                        lambda clause, user_party=None: researched.append(clause["id"]) or _finding(clause["id"]))

    findings = contractreview.review_contract(CLAUSES, [])

    assert researched == ["C1"]
    by_id = {f["clause_id"]: f for f in findings}
    assert by_id["C1"]["research_skipped"] is False
    assert by_id["C2"]["research_skipped"] is True
    assert by_id["C2"]["has_issue"] is False and by_id["C2"]["retrieved"] == []
    assert "C3" not in by_id                        # not a clause type worth a legal check


def test_triage_failure_researches_every_candidate(monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("Groq down")

    monkeypatch.setattr(contractreview, "cached_ask", broken)
    flags = contractreview.triage_clauses(CLAUSES)
    assert [f["clause_id"] for f in flags] == ["C1", "C2"]
    assert all(f["flagged"] and f["triage_error"] for f in flags)


def test_triage_runs_one_call_with_large_token_budget(monkeypatch):
    calls = []
    monkeypatch.setattr(contractreview, "cached_ask",
                        lambda prompt, system="", max_tokens=0, **kw: calls.append(max_tokens) or "[]")
    contractreview.triage_clauses(CLAUSES)
    assert calls == [3000]


def _patch_doc_intel(monkeypatch):
    monkeypatch.setattr(doc_analysis, "analyse_metadata", lambda p, t: {"contract_type": "MSA", "parties": []})
    monkeypatch.setattr(doc_analysis, "classify_clauses", lambda clauses: [
        {**c, "analysis": next(x["analysis"] for x in CLAUSES if x["id"] == c["id"])} for c in clauses])
    monkeypatch.setattr(doc_analysis, "find_missing", lambda clauses, meta: [])


def _run(clauses=CLAUSES):
    return run_document_workflow(document_title="MSA", preamble="",
                                 clauses=[{k: c[k] for k in ("id", "heading", "text")} for c in clauses])


def test_graph_skips_legal_research_when_nothing_flagged(monkeypatch):
    _patch_doc_intel(monkeypatch)
    monkeypatch.setattr(contractreview, "cached_ask", lambda *a, **kw: json.dumps([
        {"clause_id": "C1", "flagged": False}, {"clause_id": "C2", "flagged": False}]))

    def no_research(*a, **kw):
        raise AssertionError("research must not run for unflagged clauses")

    monkeypatch.setattr(contractreview, "review_clause", no_research)
    monkeypatch.setattr(review_agent, "cached_ask", no_research)

    state = _run()
    assert state["steps"] == ["document_intelligence", "risk_analysis", "evidence_validator",
                              "citation_verifier", "report_generator"]
    assert all(f["research_skipped"] for f in state["findings"])
    assert {f["status"] for f in state["findings"]} == {"no_issue"}


# ---- citation verifier before drafting ----

def test_verifier_passes_quote_found_and_support_confirmed(monkeypatch):
    calls = []
    monkeypatch.setattr(legal_research, "cached_ask",
                        lambda prompt, system="", max_tokens=0, **kw: calls.append(max_tokens) or '{"supported": true, "note": ""}')
    f = _finding(status="verified")
    review_agent.verify_citations_for_drafting([f], CLAUSES)
    assert [c["ref"] for c in f["verified_citations"]] == ["Indian Contract Act s.124"]
    assert f["status"] == "verified"
    assert calls == [800]
    assert drafting.drafting_refs(f["citations"]) == ["Indian Contract Act s.124"]


def test_verifier_rejects_quote_missing_from_source_without_model_call(monkeypatch):
    def no_llm(*a, **kw):
        raise AssertionError("support check must not run when no quote is found")

    monkeypatch.setattr(legal_research, "cached_ask", no_llm)
    f = _finding(status="verified", supporting_quote="indemnity shall be unlimited in every circumstance whatsoever")
    review_agent.verify_citations_for_drafting([f], CLAUSES)
    assert f["verified_citations"] == []
    assert f["status"] == "needs_review"
    assert drafting.drafting_refs(f["citations"]) == []


def test_verifier_failed_support_blocks_drafting(monkeypatch):
    monkeypatch.setattr(legal_research, "cached_ask", lambda *a, **kw: '{"supported": false, "note": "Overreach."}')
    f = _finding(status="verified")
    review_agent.verify_citations_for_drafting([f], CLAUSES)
    assert f["status"] == "needs_review" and f["verified_citations"] == []
    assert "Overreach." in f["reviewer_note"]


# ---- drafting + critic loop in the graph ----

def _patch_through_verifier(monkeypatch, supported=True):
    _patch_doc_intel(monkeypatch)
    monkeypatch.setattr(contractreview, "cached_ask", lambda *a, **kw: json.dumps([
        {"clause_id": "C1", "flagged": True}, {"clause_id": "C2", "flagged": False}]))
    monkeypatch.setattr(contractreview, "review_clause", lambda clause, user_party=None: _finding(clause["id"]))
    monkeypatch.setattr(review_agent, "review",
                        lambda findings, clauses: [{**f, "status": "verified" if f.get("has_issue") else "no_issue"}
                                                   for f in findings])
    monkeypatch.setattr(legal_research, "cached_ask",
                        lambda *a, **kw: json.dumps({"supported": supported, "note": ""}))


def _patch_drafter(monkeypatch, prompts):
    def fake_ask(prompt, system="", max_tokens=0, **kw):
        prompts.append((prompt, max_tokens))
        return json.dumps({"proposed_clause": f"REDRAFT-{len(prompts)}", "reason": "Cap added."})

    monkeypatch.setattr(drafting, "cached_ask", fake_ask)


def test_graph_drafts_only_from_verified_citations_and_accepts_on_pass(monkeypatch):
    _patch_through_verifier(monkeypatch)
    prompts = []
    _patch_drafter(monkeypatch, prompts)
    monkeypatch.setattr(drafting, "critique_redraft", lambda proposed, **kw: {"passed": True, "note": ""})

    state = _run()
    assert state["steps"][-4:] == ["citation_verifier", "drafting", "critic", "report_generator"]
    assert len(prompts) == 1
    prompt, max_tokens = prompts[0]
    assert "Verified legal basis: Indian Contract Act s.124" in prompt and "s.73" not in prompt
    assert max_tokens >= 3000
    f = next(f for f in state["findings"] if f["clause_id"] == "C1")
    assert f["status"] == "verified"
    assert f["redraft"]["outcome"] == "accepted" and f["redraft"]["proposed_clause"] == "REDRAFT-1"
    assert "REDRAFT-1" in state["report_md"]


def test_graph_critic_retries_then_accepts(monkeypatch):
    _patch_through_verifier(monkeypatch)
    prompts = []
    _patch_drafter(monkeypatch, prompts)
    verdicts = iter([{"passed": False, "note": "Still uncapped."}, {"passed": True, "note": ""}])
    monkeypatch.setattr(drafting, "critique_redraft", lambda proposed, **kw: next(verdicts))

    state = _run()
    f = next(f for f in state["findings"] if f["clause_id"] == "C1")
    assert f["redraft"]["outcome"] == "accepted" and f["redraft"]["critic_retries"] == 1
    assert f["redraft"]["proposed_clause"] == "REDRAFT-2"
    assert "REDRAFT-1" in prompts[1][0] and "Still uncapped." in prompts[1][0]


def test_graph_critic_cap_marks_needs_human_review_and_withholds_redraft(monkeypatch):
    _patch_through_verifier(monkeypatch)
    prompts = []
    _patch_drafter(monkeypatch, prompts)
    monkeypatch.setattr(drafting, "critique_redraft", lambda proposed, **kw: {"passed": False, "note": "Still uncapped."})

    state = _run()
    assert len(prompts) == 1 + drafting.MAX_CRITIC_RETRIES
    assert len({p for p, _ in prompts}) == 3          # repeated feedback must not replay a cached draft
    assert state["steps"].count("critic") == 3
    f = next(f for f in state["findings"] if f["clause_id"] == "C1")
    assert f["status"] == "needs_human_review" and f["evidence_status"] == "verified"
    assert f["redraft"]["outcome"] == "needs_human_review"
    assert f["redraft"]["proposed_clause"] is None and f["redraft"]["previous_draft"] is None
    assert "REDRAFT" not in state["report_md"]
    assert "needs human review" in state["report_md"]


def test_graph_does_not_draft_when_verifier_fails(monkeypatch):
    _patch_through_verifier(monkeypatch, supported=False)

    def no_draft(*a, **kw):
        raise AssertionError("drafting must not run without verified citations")

    monkeypatch.setattr(drafting, "cached_ask", no_draft)
    state = _run()
    assert "drafting" not in state["steps"]
    f = next(f for f in state["findings"] if f["clause_id"] == "C1")
    assert f["status"] == "needs_review" and "redraft" not in f


# ---- redline endpoint function shares the cap ----

@pytest.mark.parametrize("verdicts,outcome,proposed", [
    ([False, False, False], "needs_human_review", None),
    ([False, False, True], "accepted", "REDRAFT-3"),
])
def test_draft_clause_redline_cap(monkeypatch, verdicts, outcome, proposed):
    prompts = []
    _patch_drafter(monkeypatch, prompts)
    it = iter(verdicts)
    monkeypatch.setattr(drafting, "critique_redraft", lambda p, **kw: {"passed": next(it), "note": "Still uncapped."})
    res = drafting.draft_clause_redline(
        original_clause="Vendor indemnifies Client without limit.", finding_issue="Uncapped indemnity",
        suggested_fix="Cap it.", finding_status="verified", clause_type="indemnity",
        citations=[{"ref": "Indian Contract Act s.124", "verdict": "supports"}],
    )
    assert res["outcome"] == outcome and res["proposed_clause"] == proposed
    assert res["recheck_rounds"] == 3 and res["critic_retries"] == 2
    if outcome == "needs_human_review":
        assert res["status"] == "needs_human_review" and res["recheck_passed"] is False


# ---- quote matching tolerance and critic guidance ----

S74 = ("reasonable compensation not exceeding the amount so named or, as the case maybe, the penalty "
       "stipulated for. Explanation.\u2014A stipulation for increased interest")


@pytest.mark.parametrize("quote,ok", [
    ("as the case may be, the penalty stipulated for", True),          # extraction lost a space
    ("reasonable compen-\nsation not exceeding the amount", True),      # line-wrap hyphenation
    ("reasonable   compensation\nnot exceeding the amount", True),      # whitespace only
    ("as the case might be, the penalty stipulated for", False),        # different word
    ("as the case maybe the penalty stipulated for", False),            # punctuation dropped
    ("reasonable compensation exceeding the amount so named", False),   # word removed
    ('"as the case may be, the penalty stipulated for.",', True),      # enclosing quote marks are delimiters
    ("\u201cnot exceeding the amount so named\u201d", True),
    ('as the "case may be", the penalty stipulated for', False),        # inner quote marks are not stripped
])
def test_quote_matching_tolerates_only_spacing_and_hyphenation(quote, ok):
    from app.rag.citation_checks import quote_occurs_in_source

    assert quote_occurs_in_source(quote, S74) is ok


def test_critic_gets_lawfulness_guidance_for_non_compete(monkeypatch):
    prompts = []
    monkeypatch.setattr(contractreview, "gather_sources", lambda *a, **kw: [])
    monkeypatch.setattr(contractreview, "cached_ask", lambda prompt, **kw: prompts.append(prompt) or json.dumps(
        {"has_issue": False, "severity": "none", "issue": "", "explanation": "", "source_ids": []}))
    verdict = drafting.critique_redraft(
        "During employment only, the Employee shall not solicit clients; confidentiality survives termination.",
        clause_id="C4", clause_heading="Non-compete", clause_type="non_compete")
    assert verdict["passed"] is True
    assert "REDRAFT" in prompts[0] and "s.27" in prompts[0] and "during the term" in prompts[0]


def test_research_prompt_has_no_critic_guidance(monkeypatch):
    prompts = []
    monkeypatch.setattr(contractreview, "gather_sources", lambda *a, **kw: [])
    monkeypatch.setattr(contractreview, "cached_ask", lambda prompt, **kw: prompts.append(prompt) or "{}")
    contractreview.review_clause(CLAUSES[0])
    assert "REDRAFT" not in prompts[0]


# ---- reasoning-model empty replies ----

def test_empty_reply_retries_with_larger_budget_and_is_not_cached(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from app.core import cache, llm

    budgets = []

    def create(**kw):
        budgets.append(kw["max_tokens"])
        text = "" if len(budgets) < 3 else '{"ok": true}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    monkeypatch.setattr(llm, "_client", SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    assert llm.ask("p", max_tokens=3000) == '{"ok": true}'
    assert budgets == [3000, 6000, 8000]

    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(llm, "ask", lambda *a, **kw: "")
    assert cache.cached_ask("q") == ""
    assert list(tmp_path.iterdir()) == []
