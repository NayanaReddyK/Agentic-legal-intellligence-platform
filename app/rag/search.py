import sys
import chromadb
from app.rag.embeddings import BGEEncoder

_model = BGEEncoder("BAAI/bge-small-en-v1.5")
_col = chromadb.PersistentClient(path="chroma_db").get_collection("statutes")
PREFIX = "Represent this sentence for searching relevant passages: "


def search(query: str, k: int = 4) -> list[dict]:
    if k <= 0 or not query.strip():
        return []
    collection_size = _col.count()
    if collection_size == 0:
        return []
    emb = _model.encode([PREFIX + query], normalize_embeddings=True)[0].tolist()
    candidate_k = min(collection_size, max(k * 8, k + 16))
    res = _col.query(query_embeddings=[emb], n_results=candidate_k)
    out, seen = [], set()
    for document, metadata, distance in zip(
        res["documents"][0], res["metadatas"][0], res["distances"][0]
    ):
        # A long legal provision may be represented by several chunks. Do not
        # let those near-identical chunks crowd all other provisions out of top-k.
        key = (
            metadata.get("act_id", metadata.get("act", "")),
            metadata.get("chapter", ""),
            metadata.get("section", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append({"text": document, "meta": metadata, "distance": distance})
        if len(out) >= k:
            break
    return out


if __name__ == "__main__":
    for r in search(" ".join(sys.argv[1:])):
        m = r["meta"]
        print(f"\n[{m['act']} {m['year']}, s.{m['section']}: {m['title']}]  dist={r['distance']:.3f}")
        print(r["text"][:300].replace("\n", " "))
