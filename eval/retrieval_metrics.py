"""Evaluate statute retrieval against query-to-provision labels in JSONL.

Run from the repository root:
    python -m eval.retrieval_metrics

Each row may contain multiple relevant provision labels in `relevant` or a list
of labels. Labels should be human-checked against the linked official authority
before scores are reported as a final benchmark.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.rag.search import search


DEFAULT_DATASET = Path("eval/india_corporate_retrieval.jsonl")


def _labels(value: Any) -> list[dict[str, str]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _retrieved_key(result: dict[str, Any]) -> tuple[str, str]:
    meta = result.get("meta", {})
    return (str(meta.get("act_id", "")), str(meta.get("section", "")))


def evaluate(path: Path, ks: list[int], mode: str) -> dict[str, Any]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        raise ValueError(f"No evaluation queries found in {path}")

    by_k = {k: {"hits": 0, "reciprocal_rank_sum": 0.0} for k in ks}
    details: list[dict[str, Any]] = []
    for row in rows:
        expected = {_retrieved_key({"meta": label}) for label in _labels(row.get("relevant"))}
        if not expected or any(not act or not section for act, section in expected):
            raise ValueError(f"Query {row.get('id')} has no valid act_id/section labels")
        found = search(row["query"], k=max(ks), mode=mode)
        retrieved = [_retrieved_key(result) for result in found]
        first_rank = next((rank for rank, key in enumerate(retrieved, 1) if key in expected), None)
        details.append({"id": row["id"], "rank": first_rank, "expected": sorted(expected), "retrieved": retrieved})
        for k in ks:
            hit_rank = next((rank for rank, key in enumerate(retrieved[:k], 1) if key in expected), None)
            by_k[k]["hits"] += hit_rank is not None
            by_k[k]["reciprocal_rank_sum"] += 1 / hit_rank if hit_rank else 0

    n = len(rows)
    return {
        "dataset": str(path),
        "retrieval_mode": mode,
        "queries": n,
        "metrics": {
            metric: value
            for k in ks
            for metric, value in (
                (f"recall@{k}", by_k[k]["hits"] / n),
                (f"mrr@{k}", by_k[k]["reciprocal_rank_sum"] / n),
            )
        },
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--k", type=int, nargs="+", default=[1, 3, 5])
    parser.add_argument("--mode", choices=["dense", "hybrid"], default="dense")
    parser.add_argument("--output", type=Path, help="Optionally save this run as JSON")
    args = parser.parse_args()
    if any(k <= 0 for k in args.k):
        parser.error("All k values must be positive")

    result = evaluate(args.dataset, sorted(set(args.k)), args.mode)
    report = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
