"""Import selected provisions from Vaquill Open India Law Parquet files.

This deliberately reads local Parquet files only. It does not call the Vaquill
API or download legal data, and it requires explicit Act-title filters so a
large corpus cannot be embedded accidentally.
"""

from __future__ import annotations

import argparse
import hashlib
import re
from datetime import date
from pathlib import Path
from typing import Any

import chromadb
import pyarrow.parquet as pq
from app.rag.embeddings import BGEEncoder
from app.rag.corpus_manifest import find_source, verify_source_file


DB_PATH = "chroma_db"
DEFAULT_COLLECTION = "statutes"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
MAX_CHARS = 1500
DEFAULT_BATCH_SIZE = 128


def _column(columns: list[str], *candidates: str, required: bool = False) -> str | None:
    by_lower = {name.lower(): name for name in columns}
    for candidate in candidates:
        if candidate.lower() in by_lower:
            return by_lower[candidate.lower()]
    if required:
        raise ValueError(
            f"Parquet is missing a required column (tried {', '.join(candidates)}). "
            f"Available columns: {', '.join(columns)}"
        )
    return None


def _value(row: dict[str, Any], column: str | None, default: str = "") -> str:
    if column is None:
        return default
    value = row.get(column)
    if value is None:
        return default
    return str(value).strip()


def _manifest_metadata(source: dict[str, Any] | None) -> dict[str, str]:
    if source is None:
        return {}
    metadata = {
        "corpus_source_id": str(source.get("id", "")),
        "corpus_snapshot": str(source.get("dataset_release_claim", "")),
        "corpus_release_verified": str(bool(source.get("dataset_release_verified", False))).lower(),
        "corpus_license": str(source.get("license", "")),
        "corpus_attribution": str(source.get("required_attribution", "")),
        "corpus_primary_url": str(source.get("primary_source_url", "")),
        "corpus_currentness_verified": "false",
    }
    if source.get("ingestion_status") == "not_authoritative_for_current_rules":
        metadata["corpus_usage_warning"] = (
            "This source contains regulatory notifications/amendment fragments, not a "
            "consolidated current Rules text. Do not cite it as the current rule."
        )
    return metadata


def _chunks(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Keep short provisions whole; split unusually long ones on paragraph boundaries."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []

    chunks: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        while len(paragraph) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(paragraph[:limit].strip())
            paragraph = paragraph[limit:].strip()
        if paragraph and len(current) + len(paragraph) + 2 > limit:
            if current:
                chunks.append(current)
            current = paragraph
        elif paragraph:
            current = f"{current}\n\n{paragraph}".strip()
    if current:
        chunks.append(current)
    return chunks


def _section_caption(text: str, section: str, fallback: str) -> str:
    match = re.search(
        rf"\bSection\s+{re.escape(section)}\s*:\s*(.+?)(?:\*\*|\n|$)",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return fallback
    caption = re.sub(r"[*_]+", "", match.group(1)).strip(" .:-")
    return caption or fallback


def _stable_id(
    act_id: str, source_chunk_id: str, act_title: str, section: str, chunk_no: int
) -> str:
    # chunk_id is essential: the corpus can contain multiple records with the
    # same act_id and section_number (including repeated section numbers).
    identity = f"{act_id}|{source_chunk_id}|{act_title}|{section}|{chunk_no}"
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
    return f"vaquill-{digest}-{chunk_no}"


def sync_source_links(
    parquet_path: Path,
    collection_name: str = DEFAULT_COLLECTION,
    manifest_source_id: str | None = None,
) -> int:
    """Refresh publisher and mirror-link metadata without recalculating embeddings."""
    if not parquet_path.is_file():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")
    manifest_source = None
    if manifest_source_id:
        manifest_source, project_root = find_source(manifest_source_id)
        verify_source_file(manifest_source, parquet_path, project_root)

    parquet = pq.ParquetFile(parquet_path)
    columns = parquet.schema_arrow.names
    act_id_col = _column(columns, "act_id", "instrument_id", "document_id", required=True)
    source_col = _column(columns, "source_url", "source", "url")
    mirror_col = _column(columns, "mirror_url")
    publisher_col = _column(columns, "source_publisher", "publisher")
    chunk_col = _column(columns, "chunk_id")
    section_col = _column(columns, "section_number", "section", "provision_number")
    section_title_col = _column(columns, "section_title", "provision_title", "heading")
    text_col = _column(columns, "text", "section_text", "body", "provision_text")
    link_columns = [
        c for c in (
            act_id_col, chunk_col, section_col, section_title_col, text_col,
            source_col, mirror_col, publisher_col,
        ) if c
    ]

    links_by_source_chunk: dict[tuple[str, str], dict[str, str]] = {}
    for batch in parquet.iter_batches(batch_size=4096, columns=link_columns):
        for row in batch.to_pylist():
            act_id = _value(row, act_id_col)
            source_chunk_id = _value(row, chunk_col)
            if not act_id or not source_chunk_id:
                continue
            links = links_by_source_chunk.setdefault((act_id, source_chunk_id), {})
            for key, column in (
                ("source_url", source_col),
                ("mirror_url", mirror_col),
                ("source_publisher", publisher_col),
            ):
                value = _value(row, column)
                if value and not links.get(key):
                    links[key] = value
            fallback_title = _value(row, section_title_col, _value(row, "title"))
            caption = _section_caption(
                _value(row, text_col), _value(row, section_col), fallback_title
            )
            if caption:
                links["title"] = caption

    client = chromadb.PersistentClient(path=DB_PATH)
    collection = client.get_collection(collection_name)
    records = collection.get(
        where={"dataset": "vaquill-open-india-law"}, include=["metadatas"]
    )
    ids: list[str] = []
    metadatas: list[dict[str, str]] = []
    for record_id, metadata in zip(records["ids"], records["metadatas"]):
        link_data = links_by_source_chunk.get(
            (metadata.get("act_id", ""), metadata.get("chunk_id", ""))
        )
        if not link_data:
            continue
        updated = {**metadata, **link_data, **_manifest_metadata(manifest_source)}
        if updated != metadata:
            ids.append(record_id)
            metadatas.append(updated)

    for start in range(0, len(ids), 500):
        collection.update(
            ids=ids[start : start + 500],
            metadatas=metadatas[start : start + 500],
        )
    print(f"Updated source-link metadata on {len(ids)} indexed chunks.")
    return len(ids)


def ingest(
    parquet_path: Path,
    title_filters: list[str] | None = None,
    *,
    reference_filters: list[str] | None = None,
    collection_name: str = DEFAULT_COLLECTION,
    include_obsolete: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
    dry_run: bool = False,
    manifest_source_id: str | None = None,
) -> tuple[int, int]:
    if not parquet_path.is_file():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")
    if not title_filters and not reference_filters:
        raise ValueError(
            "Supply at least one --title-contains or --reference-contains filter "
            "to limit ingestion."
        )

    manifest_source: dict[str, Any] | None = None
    if manifest_source_id:
        manifest_source, project_root = find_source(manifest_source_id)
        verify_source_file(manifest_source, parquet_path, project_root)

    parquet = pq.ParquetFile(parquet_path)
    columns = parquet.schema_arrow.names
    act_col = _column(columns, "title", "act_title", "instrument_title", required=True)
    text_col = _column(columns, "text", "section_text", "body", "provision_text", required=True)
    section_col = _column(columns, "section_number", "section", "provision_number", required=True)
    act_id_col = _column(columns, "act_id", "instrument_id", "document_id")
    source_chunk_col = _column(columns, "chunk_id")
    chapter_col = _column(columns, "chapter", "chapter_number")
    section_title_col = _column(columns, "section_title", "provision_title", "heading")
    year_col = _column(columns, "year", "enactment_year")
    state_col = _column(columns, "state", "jurisdiction")
    act_status_col = _column(columns, "act_status", "status")
    section_status_col = _column(columns, "section_status", "provision_status")
    in_force_col = _column(columns, "in_force")
    reference_col = _column(columns, "acts_referenced", "references")
    source_col = _column(columns, "source_url", "source", "url")
    mirror_col = _column(columns, "mirror_url")
    publisher_col = _column(columns, "source_publisher", "publisher")

    columns_to_read = sorted({
        column
        for column in (
            act_col,
            None if dry_run else text_col,
            section_col,
            act_id_col,
            source_chunk_col,
            chapter_col,
            section_title_col,
            year_col,
            state_col,
            act_status_col,
            section_status_col,
            in_force_col,
            reference_col,
            source_col,
            mirror_col,
            publisher_col,
        )
        if column is not None
    })

    title_matchers = [term.casefold() for term in (title_filters or [])]
    reference_matchers = [term.casefold() for term in (reference_filters or [])]
    excluded_statuses = {"repealed", "spent", "superseded", "repealed_in_part"}
    count = 0
    matched_records = 0
    skipped_obsolete = 0
    skipped_missing_section = 0
    model: BGEEncoder | None = None
    collection = None
    pending_ids: list[str] = []
    pending_docs: list[str] = []
    pending_metas: list[dict[str, str]] = []
    skipped_existing = 0

    def flush() -> None:
        nonlocal model, collection, pending_ids, pending_docs, pending_metas, skipped_existing
        if not pending_docs or dry_run:
            pending_ids, pending_docs, pending_metas = [], [], []
            return
        if model is None:
            model = BGEEncoder(EMBED_MODEL)
        if collection is None:
            client = chromadb.PersistentClient(path=DB_PATH)
            collection = client.get_or_create_collection(
                collection_name, metadata={"hnsw:space": "cosine"}
            )
        existing_ids = set(collection.get(ids=pending_ids, include=[]) ["ids"])
        new_rows = [
            (record_id, document, metadata)
            for record_id, document, metadata in zip(pending_ids, pending_docs, pending_metas)
            if record_id not in existing_ids
        ]
        skipped_existing += len(pending_ids) - len(new_rows)
        if not new_rows:
            pending_ids, pending_docs, pending_metas = [], [], []
            return
        new_ids, new_docs, new_metas = map(list, zip(*new_rows))
        vectors = model.encode(
            new_docs,
            batch_size=32,
            normalize_embeddings=True,
            show_progress_bar=True,
        )
        collection.upsert(
            ids=new_ids,
            documents=new_docs,
            metadatas=new_metas,
            embeddings=vectors.tolist(),
        )
        pending_ids, pending_docs, pending_metas = [], [], []

    for batch in parquet.iter_batches(batch_size=2048, columns=columns_to_read):
        for row in batch.to_pylist():
            act_title = _value(row, act_col)
            title_matches = any(term in act_title.casefold() for term in title_matchers)
            references = row.get(reference_col) if reference_col else None
            if isinstance(references, str):
                references = [references]
            reference_matches = any(
                term in str(reference).casefold()
                for term in reference_matchers
                for reference in (references or [])
            )
            if not (title_matches or reference_matches):
                continue

            act_status = _value(row, act_status_col)
            section_status = _value(row, section_status_col)
            if not include_obsolete and (
                act_status.casefold() in excluded_statuses
                or section_status.casefold() in excluded_statuses
            ):
                skipped_obsolete += 1
                continue

            section = _value(row, section_col)
            if not section:
                skipped_missing_section += 1
                continue
            matched_records += 1
            if dry_run:
                continue

            body = _value(row, text_col)
            if not body:
                continue
            section_title = _section_caption(
                body,
                section,
                _value(row, section_title_col, act_title),
            )
            year = _value(row, year_col)
            act_id = _value(row, act_id_col, act_title)
            source_chunk_id = _value(row, source_chunk_col, f"{act_id}-{section}")
            chapter = _value(row, chapter_col)
            jurisdiction = _value(row, state_col, "central")
            header = f"{act_title} {year}, section {section}: {section_title}".strip()
            # Open India Law's current `text` values already include an Act,
            # chapter, and section header. Avoid prepending a duplicate header.
            source_text = body if body.startswith("Act:") else f"{header}\n{body}"
            pieces = _chunks(source_text)

            for chunk_no, piece in enumerate(pieces):
                pending_ids.append(
                    _stable_id(act_id, source_chunk_id, act_title, section, chunk_no)
                )
                pending_docs.append(piece)
                pending_metas.append({
                    "act": act_title,
                    "act_id": act_id,
                    "chunk_id": source_chunk_id,
                    "chapter": chapter,
                    "year": year,
                    "section": section,
                    "title": section_title,
                    "jurisdiction": jurisdiction,
                    "act_status": act_status,
                    "section_status": section_status,
                    "in_force": _value(row, in_force_col),
                    "source_url": _value(row, source_col),
                    "mirror_url": _value(row, mirror_col),
                    "source_publisher": _value(row, publisher_col),
                    "dataset": "vaquill-open-india-law",
                    **_manifest_metadata(manifest_source),
                    "ingested": date.today().isoformat(),
                })
                count += 1
                if len(pending_docs) >= batch_size:
                    flush()

    flush()
    if dry_run:
        print(
            f"Dry run: matched {matched_records} source records; "
            "no embeddings or database writes made."
        )
    else:
        size = collection.count() if collection is not None else 0
        print(
            f"Processed {count} chunks into {collection_name}; "
            f"skipped {skipped_existing} stable IDs already present. Collection size: {size}"
        )
    if skipped_obsolete:
        print(f"Skipped {skipped_obsolete} provisions marked repealed, spent, or superseded.")
    if skipped_missing_section:
        print(f"Skipped {skipped_missing_section} matching source records without a section number.")
    return count, skipped_obsolete


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import selected provisions from a local Vaquill Open India Law Parquet file."
    )
    parser.add_argument("--parquet", required=True, type=Path, help="Local Parquet file path")
    parser.add_argument(
        "--title-contains",
        action="append",
        help="Act/instrument title substring to include; repeat to include more titles",
    )
    parser.add_argument(
        "--reference-contains",
        action="append",
        help="Referenced Act name substring to include; repeat to include more Acts",
    )
    parser.add_argument("--collection", default=DEFAULT_COLLECTION)
    parser.add_argument(
        "--manifest-source",
        help="Verify this Parquet file against corpus/manifest.json and attach source metadata",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--sync-source-links-only",
        action="store_true",
        help="Update publisher and mirror URL metadata without calculating embeddings",
    )
    parser.add_argument(
        "--include-obsolete",
        action="store_true",
        help="Include provisions explicitly marked repealed, spent, or superseded",
    )
    parser.add_argument("--dry-run", action="store_true", help="Count matches without indexing")
    args = parser.parse_args()
    if args.sync_source_links_only:
        sync_source_links(args.parquet, args.collection, args.manifest_source)
        return
    ingest(
        args.parquet,
        args.title_contains,
        reference_filters=args.reference_contains,
        collection_name=args.collection,
        include_obsolete=args.include_obsolete,
        batch_size=args.batch_size,
        dry_run=args.dry_run,
        manifest_source_id=args.manifest_source,
    )


if __name__ == "__main__":
    main()
