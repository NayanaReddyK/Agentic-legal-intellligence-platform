"""Preview or ingest one official Companies Act Rules PDF into Chroma."""

from __future__ import annotations

import argparse
import hashlib
import re
from datetime import date
from pathlib import Path

import chromadb
import fitz

from app.rag.corpus_manifest import DEFAULT_MANIFEST, find_source
from app.rag.embeddings import BGEEncoder


DB_PATH = "chroma_db"
COLLECTION = "statutes"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
MAX_CHARS = 1400
RULE_RE = re.compile(
    r"(?im)^\s*(?:rule\s+)?(\d{1,3}[A-Z]?)\s*\.\s+([^\n]{3,180})\s*$"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _instrument_id(title: str) -> str:
    """Give each Rules instrument a stable identity distinct from the parent Act."""
    slug = re.sub(r"[^a-z0-9]+", "_", title.casefold()).strip("_")
    return f"IN_RULES_{slug}"


def read_pdf(path: Path) -> tuple[str, int]:
    with fitz.open(path) as pdf:
        pages = [page.get_text("text", sort=True) for page in pdf]
        page_count = len(pdf)
    text = "\n".join(pages)
    # Remove recurring India Code footer/page-number lines, retaining rule text.
    text = re.sub(r"(?m)^\s*(?:IndiaCode|\d{1,3})\s*$", "", text)
    return text, page_count


def split_document(text: str) -> list[dict[str, str]]:
    matches = list(RULE_RE.finditer(text))
    if not matches:
        raise ValueError(
            "No numbered rule headings were detected. Check the PDF text layer/OCR; "
            "refusing to silently index arbitrary page fragments."
        )

    rules: list[dict[str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.start():end].strip()
        if len(body) < 12:
            continue
        rules.append({"number": match.group(1), "title": match.group(2).strip(), "text": body})
    return rules


def chunk_rule(text: str) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > MAX_CHARS:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(paragraph[:MAX_CHARS])
            paragraph = paragraph[MAX_CHARS:]
        if current and len(current) + len(paragraph) + 2 > MAX_CHARS:
            chunks.append(current)
            current = ""
        current = f"{current}\n\n{paragraph}".strip()
    if current:
        chunks.append(current)
    return chunks


def resolve_document(source: dict, project_root: Path, title: str, override: Path | None) -> tuple[Path, dict]:
    documents = source.get("initial_rule_sets", [])
    matches = [item for item in documents if item.get("title") == title]
    if len(matches) != 1:
        raise ValueError(f"Expected one rule set titled {title!r}; found {len(matches)}.")
    item = matches[0]
    candidate = override if override else project_root / item["local_path"]
    candidate = candidate.resolve()
    try:
        candidate.relative_to(project_root.resolve())
    except ValueError as exc:
        raise ValueError("PDF must be inside the project directory.") from exc
    if not candidate.is_file():
        raise FileNotFoundError(
            f"Rules PDF is not present: {candidate}. Download it from the official India Code link first."
        )
    return candidate, item


def run(args: argparse.Namespace) -> None:
    source, project_root = find_source(args.manifest_source, args.manifest)
    if source.get("authority_type") != "rules":
        raise ValueError("Manifest source is not a rules collection.")
    pdf_path, document = resolve_document(source, project_root, args.title, args.pdf)
    with pdf_path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise ValueError("The selected file does not have a PDF signature.")

    text, page_count = read_pdf(pdf_path)
    rules = split_document(text)
    chunks = [
        (rule, number, piece)
        for rule in rules
        for number, piece in enumerate(chunk_rule(rule["text"]))
    ]
    digest = sha256_file(pdf_path)
    print(f"PDF: {pdf_path.relative_to(project_root)}")
    print(f"SHA-256: {digest}")
    print(f"Pages: {page_count}; rules: {len(rules)}; chunks: {len(chunks)}")
    for rule in rules[:5]:
        print(f"  Rule {rule['number']}: {rule['title']}")

    if args.dry_run:
        print("Dry run only; ChromaDB was not changed.")
        return

    encoder = BGEEncoder(EMBED_MODEL)
    client = chromadb.PersistentClient(path=DB_PATH)
    collection = client.get_or_create_collection(
        COLLECTION, metadata={"hnsw:space": "cosine"}
    )
    ids: list[str] = []
    docs: list[str] = []
    metadatas: list[dict] = []
    prefix = f"rules-{args.manifest_source}-{digest[:12]}"
    instrument_id = _instrument_id(args.title)
    for rule, chunk_no, piece in chunks:
        ids.append(f"{prefix}-r{rule['number']}-{chunk_no}")
        docs.append(f"{args.title}, rule {rule['number']}: {rule['title']}\n{piece}")
        metadatas.append({
            "act": args.title,
            "act_id": instrument_id,
            "instrument_id": instrument_id,
            "parent_act": "The Companies Act, 2013",
            "provision_type": "rule",
            "year": "2014",
            "section": f"Rule {rule['number']}",
            "title": rule["title"],
            "source_id": args.manifest_source,
            "source_title": args.title,
            "source_url": document.get("official_url") or source.get("primary_source_url", ""),
            "source_file": pdf_path.relative_to(project_root).as_posix(),
            "source_sha256": digest,
            "source_page_count": page_count,
            "currentness_verified": False,
            "license": source.get("license", ""),
            "attribution": source.get("required_attribution", ""),
            "ingested": date.today().isoformat(),
        })

    embeddings = encoder.encode(docs, normalize_embeddings=True, show_progress_bar=True)
    collection.upsert(
        ids=ids, documents=docs, metadatas=metadatas, embeddings=embeddings.tolist()
    )
    print(f"Upserted {len(docs)} chunks. Collection size: {collection.count()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--manifest-source", default="mca_companies_act_rules_2014")
    parser.add_argument("--title", required=True, help="Exact rule-set title from the corpus manifest")
    parser.add_argument("--pdf", type=Path, help="Override the manifest's local PDF path")
    parser.add_argument("--dry-run", action="store_true", help="Inspect PDF/chunks without writing to Chroma")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
