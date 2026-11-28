"""Read and verify the tracked manifest for local legal-corpus sources."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


DEFAULT_MANIFEST = Path("corpus/manifest.json")


def read_manifest(path: Path = DEFAULT_MANIFEST) -> tuple[dict[str, Any], Path]:
    path = path.resolve()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("manifest_schema_version") != 1:
        raise ValueError("Unsupported corpus manifest schema version.")
    if not isinstance(manifest.get("sources"), list):
        raise ValueError("Corpus manifest must contain a sources list.")
    return manifest, path.parent.parent


def find_source(source_id: str, path: Path = DEFAULT_MANIFEST) -> tuple[dict[str, Any], Path]:
    manifest, root = read_manifest(path)
    matches = [source for source in manifest["sources"] if source.get("id") == source_id]
    if len(matches) != 1:
        raise ValueError(f"Expected one manifest source named {source_id!r}; found {len(matches)}.")
    return matches[0], root


def verify_source_file(
    source: dict[str, Any], file_path: Path, project_root: Path
) -> dict[str, Any]:
    """Verify that a file is declared for this source and matches its size/hash."""
    resolved = file_path.resolve()
    root = project_root.resolve()
    try:
        relative = resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError("Source file must be inside the project directory.") from exc

    declarations = [item for item in source.get("local_files", []) if item.get("path") == relative]
    if len(declarations) != 1:
        raise ValueError(f"{relative} is not declared exactly once for source {source.get('id')}.")
    if not resolved.is_file():
        raise FileNotFoundError(resolved)

    declaration = declarations[0]
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    actual_hash = digest.hexdigest()
    actual_size = resolved.stat().st_size
    if declaration.get("sha256") and actual_hash != declaration["sha256"].lower():
        raise ValueError(f"SHA-256 mismatch for {relative}.")
    if declaration.get("bytes") and actual_size != int(declaration["bytes"]):
        raise ValueError(f"File-size mismatch for {relative}.")
    return {"path": relative, "bytes": actual_size, "sha256": actual_hash}


def inspect_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    manifest, root = read_manifest(path)
    results = []
    for source in manifest["sources"]:
        files = []
        for declaration in source.get("local_files", []):
            file_path = root / declaration["path"]
            if not file_path.is_file():
                files.append({"path": declaration["path"], "status": "not_present_locally"})
                continue
            files.append({
                **verify_source_file(source, file_path, root),
                "status": "verified",
            })
        results.append({
            "id": source.get("id"),
            "source_name": source.get("source_name"),
            "ingestion_status": source.get("ingestion_status"),
            "local_files": files,
        })
    return {"manifest": str(path), "sources": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()
    print(json.dumps(inspect_manifest(args.manifest), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
