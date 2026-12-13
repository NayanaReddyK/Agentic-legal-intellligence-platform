import re
import sys

import chromadb
from rank_bm25 import BM25Okapi


_model = None
_model_attempted = False
_col = chromadb.PersistentClient(path="chroma_db").get_collection("statutes")
_history_col = None
_history_collection_checked = False
_history_bm25_index = None
_history_bm25_records = None
PREFIX = "Represent this sentence for searching relevant passages: "
_bm25_index = None
_bm25_records = None


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _provision_key(metadata: dict) -> tuple[str, str, str]:
    return (
        metadata.get("instrument_id", metadata.get("act_id", metadata.get("act", ""))),
        metadata.get("chapter", ""),
        metadata.get("section", ""),
    )


def _get_bm25():
    """Build a local lexical index once for the current Chroma collection."""
    global _bm25_index, _bm25_records
    if _bm25_index is None:
        records = _col.get(include=["documents", "metadatas"])
        _bm25_records = list(zip(records["documents"], records["metadatas"]))
        _bm25_index = BM25Okapi([_tokens(document or "") for document, _ in _bm25_records])
    return _bm25_index, _bm25_records


def _get_history_collection():
    """Load the optional Vaquill MCA notification/amendment collection."""
    global _history_col, _history_collection_checked
    if not _history_collection_checked:
        _history_collection_checked = True
        try:
            _history_col = chromadb.PersistentClient(path="chroma_db").get_collection(
                "mca_regulatory_history"
            )
        except Exception:
            _history_col = None
    return _history_col


def _get_model():
    """Lazy-load BGE encoder once; return None if torch cannot initialize (e.g. reload)."""
    global _model, _model_attempted
    if not _model_attempted:
        _model_attempted = True
        try:
            from app.rag.embeddings import BGEEncoder

            _model = BGEEncoder("BAAI/bge-small-en-v1.5")
        except Exception:
            _model = None
    return _model


def _bm25_only_search(query: str, k: int) -> list[dict]:
    bm25, records = _get_bm25()
    if not records:
        return []
    scores = bm25.get_scores(_tokens(query))
    top = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[: max(k * 4, k)]
    out, seen = [], set()
    for idx in top:
        document, metadata = records[idx]
        key = _provision_key(metadata)
        if key in seen:
            continue
        seen.add(key)
        out.append({"text": document, "meta": metadata, "distance": None})
        if len(out) >= k:
            break
    return out


def search(query: str, k: int = 4, mode: str = "dense") -> list[dict]:
    if k <= 0 or not query.strip():
        return []
    if mode not in {"dense", "hybrid"}:
        raise ValueError("mode must be 'dense' or 'hybrid'")
    collection_size = _col.count()
    if collection_size == 0:
        return []

    model = _get_model()
    if model is None:
        return _bm25_only_search(query, k)

    emb = model.encode([PREFIX + query], normalize_embeddings=True)[0].tolist()
    candidate_k = min(collection_size, max(k * 8, k + 16))
    dense = _col.query(query_embeddings=[emb], n_results=candidate_k)

    if mode == "dense":
        out, seen = [], set()
        for document, metadata, distance in zip(
            dense["documents"][0], dense["metadatas"][0], dense["distances"][0]
        ):
            # Long legal provisions can occupy several nearby chunks.
            key = _provision_key(metadata)
            if key in seen:
                continue
            seen.add(key)
            out.append({"text": document, "meta": metadata, "distance": distance})
            if len(out) >= k:
                break
        return out

    bm25, records = _get_bm25()
    lexical_scores = bm25.get_scores(_tokens(query))
    lexical_top = sorted(
        range(len(lexical_scores)), key=lexical_scores.__getitem__, reverse=True
    )[:candidate_k]

    # Reciprocal-rank fusion combines semantic and lexical rankings without
    # comparing BM25 scores directly with cosine distances.
    fused: dict[tuple[str, str, str], dict] = {}
    for rank, (document, metadata, distance) in enumerate(
        zip(dense["documents"][0], dense["metadatas"][0], dense["distances"][0]), 1
    ):
        key = _provision_key(metadata)
        entry = fused.setdefault(
            key,
            {"text": document, "meta": metadata, "distance": distance, "rrf": 0.0},
        )
        entry["rrf"] += 1 / (60 + rank)
    for rank, index in enumerate(lexical_top, 1):
        document, metadata = records[index]
        key = _provision_key(metadata)
        entry = fused.setdefault(
            key,
            {"text": document, "meta": metadata, "distance": None, "rrf": 0.0},
        )
        entry["rrf"] += 1 / (60 + rank)

    return sorted(fused.values(), key=lambda item: item["rrf"], reverse=True)[:k]


def search_mca_history(query: str, k: int = 3) -> list[dict]:
    """Search Vaquill MCA notification/amendment fragments as historical evidence.

    This collection is deliberately separate from the principal statute search.
    Its records are not consolidated Rules and are not certified current.
    """
    if k <= 0 or not query.strip():
        return []
    collection = _get_history_collection()
    if collection is None or collection.count() == 0:
        return []

    model = _get_model()
    if model is None:
        return []

    embedding = model.encode([PREFIX + query], normalize_embeddings=True)[0].tolist()
    candidate_k = min(collection.count(), max(k * 8, k + 16))
    result = collection.query(
        query_embeddings=[embedding],
        n_results=candidate_k,
        include=["documents", "metadatas", "distances"],
    )
    fused = {}
    for rank, (document, metadata, distance) in enumerate(zip(
        result["documents"][0], result["metadatas"][0], result["distances"][0]
    ), 1):
        key = _provision_key(metadata)
        entry = fused.setdefault(
            key, {"text": document, "meta": metadata, "distance": distance, "rrf": 0.0}
        )
        entry["rrf"] += 1 / (60 + rank)

    global _history_bm25_index, _history_bm25_records
    if _history_bm25_index is None:
        records = collection.get(include=["documents", "metadatas"])
        _history_bm25_records = list(zip(records["documents"], records["metadatas"]))
        _history_bm25_index = BM25Okapi(
            [_tokens(document or "") for document, _ in _history_bm25_records]
        )
    lexical_scores = _history_bm25_index.get_scores(_tokens(query))
    lexical_top = sorted(
        range(len(lexical_scores)), key=lexical_scores.__getitem__, reverse=True
    )[:candidate_k]
    for rank, index in enumerate(lexical_top, 1):
        document, metadata = _history_bm25_records[index]
        key = _provision_key(metadata)
        entry = fused.setdefault(
            key, {"text": document, "meta": metadata, "distance": None, "rrf": 0.0}
        )
        entry["rrf"] += 1 / (60 + rank)

    ranked = sorted(fused.values(), key=lambda item: item["rrf"], reverse=True)
    explicit_rule = re.search(r"\brule\s*([0-9]{1,3}[a-z]?)\b", query, re.IGNORECASE)
    if explicit_rule:
        rule_number = re.escape(explicit_rule.group(1))
        exact_rule_hits = [
            entry for entry in ranked
            if re.search(rf"\brules?\s*{rule_number}\b", entry["text"], re.IGNORECASE)
        ]
        if exact_rule_hits:
            ranked = exact_rule_hits

    out, seen = [], set()
    for entry in ranked:
        key = _provision_key(entry["meta"])
        if key in seen:
            continue
        seen.add(key)
        entry.pop("rrf", None)
        out.append(entry)
        if len(out) >= k:
            break
    return out


if __name__ == "__main__":
    for result in search(" ".join(sys.argv[1:])):
        meta = result["meta"]
        distance = result["distance"]
        rank_value = f"{distance:.3f}" if distance is not None else "BM25-only"
        print(
            f"\n[{meta.get('act', '')} {meta.get('year', '')}, "
            f"s.{meta.get('section', '')}: {meta.get('title', '')}] "
            f"dist={rank_value}"
        )
        print(result["text"][:300].replace("\n", " "))
