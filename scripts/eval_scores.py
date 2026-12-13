"""Score the review graph on the five hand-labelled contracts in tests/contracts.

Measures clause-type precision/recall/F1, clause-to-section Recall@k, the unverifiable-citation rate with the
verifier off (raw research output) and on (what the graph presents), research calls skipped by the risk gate,
and critic outcomes. Uses a fresh temporary LLM cache unless --use-cache is given.

    venv\\Scripts\\python.exe scripts\\eval_scores.py [--use-cache] [--resume RUN_DIR] [contract_01 ...]
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

CONTRACTS = [f"contract_0{i}" for i in range(1, 6)]
TRUTH_TYPE = {"penalty": "penalty_liquidated_damages"}
KS = (1, 3, 5)


def _ref(meta: dict) -> str:
    return f"{meta['act']} s.{meta['section']}"


def _quote_ok(quote: str, source: str) -> bool:
    from app.agents.review_agent import _quote_in_source

    return bool(source) and _quote_in_source(quote or "", source)


def unverifiable(findings: list[dict]) -> tuple[int, int]:
    """(citations shown, citations whose supporting quote does not occur in that cited source)."""
    shown = bad = 0
    for f in findings:
        if not f.get("has_issue") or not f.get("clause_id"):
            continue
        for c in f.get("citations") or []:
            shown += 1
            bad += not _quote_ok(f.get("supporting_quote", ""), (f.get("evidence") or {}).get(c.get("ref"), ""))
    return shown, bad


def run_contract(name: str, calls: Counter) -> dict:
    from app.agents import supervisor
    from app.core.parser import load_contract, segment_clauses

    seg = segment_clauses(load_contract(f"tests/contracts/{name}.txt"))
    raw_findings: list[dict] = []
    state: dict = {}
    t0, before = time.time(), calls["groq"]
    for update in supervisor._compiled_graph.stream(
        {"document_title": name, "preamble": seg["preamble"], "clauses": seg["clauses"],
         "task": "contract_review", "steps": []},
        stream_mode="updates",
    ):
        for node, delta in update.items():
            if node == "legal_research":
                raw_findings = copy.deepcopy(delta.get("findings") or [])
            state.update(delta or {})
    findings = state.get("findings") or []
    keep = ("clause_id", "type", "has_issue", "status", "severity", "issue", "research_skipped",
            "supporting_quote", "citations", "evidence", "redraft", "citation_verifier", "reviewer_note")
    return {
        "contract": name, "seconds": round(time.time() - t0, 1), "groq_calls": calls["groq"] - before,
        "steps": state.get("steps"),
        "clause_types": {c["id"]: (c.get("analysis") or {}).get("type") for c in state.get("clauses") or []},
        "risk_flags": state.get("risk_flags") or [],
        "raw_findings": [{k: f.get(k) for k in keep} for f in raw_findings],
        "findings": [{k: f.get(k) for k in keep} for f in findings],
    }


def clause_type_scores(runs: list[dict], truths: dict) -> dict:
    per = defaultdict(lambda: Counter(tp=0, fp=0, fn=0, fp_unlabelled=0))
    for r in runs:
        labels = {f"C{t['clause']}": TRUTH_TYPE.get(t["type"], t["type"])
                  for t in truths[r["contract"]] if t["clause"]}
        types = set(labels.values())
        for cid, pred in r["clause_types"].items():
            gold = labels.get(cid)
            if pred in types and pred != gold:
                per[pred]["fp"] += 1
                per[pred]["fp_unlabelled"] += gold is None
        for cid, gold in labels.items():
            pred = r["clause_types"].get(cid)
            per[gold]["tp" if pred == gold else "fn"] += 1
    rows, tot = {}, Counter()
    for t, c in sorted(per.items()):
        rows[t] = {**dict(c), **_prf(c)}
        tot.update(c)
    macro = {m: round(sum(r[m] for r in rows.values()) / len(rows), 3) for m in ("precision", "recall", "f1")}
    return {"per_type": rows, "micro": {**dict(tot), **_prf(tot)}, "macro": macro}


def _prf(c: Counter) -> dict:
    p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 0.0
    r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3)}


def recall_at_k(truths: dict) -> dict:
    """Query = the production research query built from the gold clause type and clause text."""
    from app.core.parser import load_contract, segment_clauses
    from app.rag.search import search

    out = {}
    for mode in ("dense", "hybrid"):
        per_clause = []
        for name in CONTRACTS:
            clauses = {c["id"]: c for c in segment_clauses(load_contract(f"tests/contracts/{name}.txt"))["clauses"]}
            for t in truths[name]:
                if not t["clause"] or not t["statute"]:
                    continue
                c = clauses[f"C{t['clause']}"]
                ctype = TRUTH_TYPE.get(t["type"], t["type"])
                ranked: list[str] = []
                for hit in search(f"{ctype.replace('_', ' ')} {c['text'][:400]}", k=25, mode=mode):
                    if _ref(hit["meta"]) not in ranked:
                        ranked.append(_ref(hit["meta"]))
                gold = set(t["statute"])
                per_clause.append({"contract": name, "clause": c["id"], "gold": sorted(gold), "top5": ranked[:5],
                                   **{f"R@{k}": round(len(gold & set(ranked[:k])) / len(gold), 3) for k in KS}})
        out[mode] = {"n": len(per_clause),
                     **{f"R@{k}": round(sum(p[f"R@{k}"] for p in per_clause) / len(per_clause), 3) for k in KS},
                     "per_clause": per_clause}
    return out


def summarize(runs: list[dict]) -> dict:
    off = [unverifiable(r["raw_findings"]) for r in runs]
    on = [unverifiable(r["findings"]) for r in runs]
    critic = Counter()
    for r in runs:
        for f in r["findings"]:
            rd = f.get("redraft") or {}
            if rd.get("outcome") == "accepted":
                critic["passed_first_time" if rd["critic_retries"] == 0 else "passed_after_retry"] += 1
            elif rd.get("outcome"):
                critic[rd["outcome"]] += 1
    flags = [f for r in runs for f in r["risk_flags"]]
    checked = [f["citation_verifier"] for r in runs for f in r["findings"] if f.get("citation_verifier")]
    return {
        "citation_verifier": {
            "verified_findings_checked": len(checked),
            "passed": sum(bool(v.get("supported")) for v in checked),
            "rejected_quote_not_in_source": sum(v.get("note") == "No cited quote occurs in its source text."
                                                for v in checked),
            "rejected_support": sum(not v.get("supported") and v.get("note") != "No cited quote occurs in its source text."
                                    for v in checked),
        },
        "unverifiable": {
            "off": {"shown": sum(s for s, _ in off), "unverifiable": sum(b for _, b in off)},
            "on": {"shown": sum(s for s, _ in on), "unverifiable": sum(b for _, b in on)},
        },
        "risk_gate": {"candidate_clauses": len(flags), "flagged": sum(bool(f["flagged"]) for f in flags),
                      "research_skipped": sum(1 for r in runs for f in r["findings"] if f.get("research_skipped"))},
        "critic": dict(critic),
        "status_counts": dict(Counter(f["status"] for r in runs for f in r["findings"])),
        "groq_calls": sum(r["groq_calls"] for r in runs),
        "per_contract": [{"contract": r["contract"], "groq_calls": r["groq_calls"], "seconds": r["seconds"],
                          "skipped": sum(1 for f in r["findings"] if f.get("research_skipped")),
                          "off": unverifiable(r["raw_findings"]), "on": unverifiable(r["findings"])} for r in runs],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("contracts", nargs="*", default=CONTRACTS)
    ap.add_argument("--use-cache", action="store_true", help="reuse llm_cache instead of a fresh temp cache")
    ap.add_argument("--resume", help="existing run directory; contracts already saved there are not re-run")
    args = ap.parse_args()

    from app.core import cache, llm

    run_dir = Path(args.resume) if args.resume else ROOT / "eval" / f"scores_{datetime.now():%Y-%m-%d_%H%M}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if not args.use_cache:
        cache.CACHE_DIR = tempfile.mkdtemp(prefix="nyaya_eval_cache_")
    calls = Counter()
    real_ask = llm.ask

    def counting_ask(*a, **kw):
        calls["groq"] += 1
        return real_ask(*a, **kw)

    llm.ask = counting_ask
    truths = {n: json.load(open(f"tests/contracts/{n}truth.json", encoding="utf-8"))["planted_issues"]
              for n in CONTRACTS}

    runs = []
    for name in args.contracts:
        path = run_dir / f"{name}.json"
        if path.exists():
            runs.append(json.loads(path.read_text(encoding="utf-8")))
            print(f"{name}: loaded from {path}")
            continue
        r = run_contract(name, calls)
        path.write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
        runs.append(r)
        print(f"{name}: {r['groq_calls']} Groq calls, {r['seconds']} s")

    results = {
        "date": datetime.now().isoformat(timespec="minutes"),
        "model": llm.MODEL, "review_model": llm.REVIEW_MODEL,
        "cache": "reused llm_cache" if args.use_cache else f"fresh ({cache.CACHE_DIR})",
        "contracts": [r["contract"] for r in runs],
        "clause_type": clause_type_scores(runs, truths),
        "recall_at_k": recall_at_k(truths),
        **summarize(runs),
    }
    (run_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    brief = {k: v for k, v in results.items() if k not in ("recall_at_k",)}
    brief["recall_at_k"] = {m: {k: v for k, v in d.items() if k != "per_clause"} for m, d in results["recall_at_k"].items()}
    print(json.dumps(brief, indent=2))
    print(f"Saved {run_dir / 'results.json'}")


if __name__ == "__main__":
    main()
