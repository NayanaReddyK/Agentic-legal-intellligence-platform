"""Diagnostic evaluation runner for Indian corporate-law compliance and citation checks."""

from __future__ import annotations

import json
from pathlib import Path

from app.agents import compliance, doc_analysis
from app.core.redact import redact_text
from app.rag.citation_checks import quote_occurs_in_source

EVAL_PATH = Path(__file__).resolve().parents[1] / "corpus" / "eval_indian_corporate.json"


def run_evaluation(path: Path = EVAL_PATH) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    rules = {r["rule_id"]: r for r in compliance.load_rules()}

    app_total = app_pass = 0
    det_total = det_pass = 0

    for case in data.get("compliance_cases") or []:
        meta = case.get("metadata") or {}
        text = case.get("text") or ""
        facts = compliance.extract_fact_profile(meta, [{"id": "C1", "heading": "Body", "text": text}], text)

        for rid, expected in (case.get("expected_applicability") or {}).items():
            app_total += 1
            actual = compliance.evaluate_applicability(rules[rid]["applies_if"], facts)
            if actual == expected:
                app_pass += 1

        for rid, expected in (case.get("expected_deterministic") or {}).items():
            det_total += 1
            det_key = (rules[rid].get("check") or {}).get("deterministic", "")
            actual, _ = compliance._det_check(det_key, meta, text)
            if actual == expected:
                det_pass += 1

    q_total = q_pass = 0
    for qcase in data.get("quote_verification_cases") or []:
        q_total += 1
        actual = quote_occurs_in_source(qcase["quote"], qcase["source"])
        if actual == qcase["expected"]:
            q_pass += 1

    pii_total = pii_pass = 0
    for pcase in data.get("pii_redaction_cases") or []:
        pii_total += 1
        redacted, _ = redact_text(pcase["text"])
        if all(tok in redacted for tok in pcase["expected_tokens"]):
            pii_pass += 1

    inc_total = inc_pass = 0
    for icase in data.get("inconsistency_cases") or []:
        inc_total += 1
        issues = doc_analysis.find_inconsistencies(icase["clauses"], icase["metadata"])
        found_types = {i["type"] for i in issues}
        if all(t in found_types for t in icase["expected_types"]):
            inc_pass += 1

    return {
        "applicability_accuracy": f"{app_pass}/{app_total}",
        "deterministic_check_accuracy": f"{det_pass}/{det_total}",
        "quote_verification_accuracy": f"{q_pass}/{q_total}",
        "pii_redaction_accuracy": f"{pii_pass}/{pii_total}",
        "inconsistency_detection_accuracy": f"{inc_pass}/{inc_total}",
        "all_passed": (
            app_pass == app_total
            and det_pass == det_total
            and q_pass == q_total
            and pii_pass == pii_total
            and inc_pass == inc_total
        ),
    }


if __name__ == "__main__":
    summary = run_evaluation()
    print(json.dumps(summary, indent=2))
    raise SystemExit(0 if summary["all_passed"] else 1)
