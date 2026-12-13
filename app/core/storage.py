"""Private local file storage helper for uploaded matter documents."""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(15 * 1024 * 1024)))


def get_storage_root() -> Path:
    root = Path(os.getenv("PRIVATE_UPLOAD_DIR", "data/private_uploads"))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_filename(filename: str) -> str:
    base = Path(filename).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned or "document"


def save_private_upload(matter_id: int, filename: str, content: bytes) -> dict[str, str | int]:
    """Validate, hash, and store an uploaded file outside public paths."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
    if not content:
        raise ValueError("Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")

    file_hash = hashlib.sha256(content).hexdigest()
    safe_name = _safe_filename(filename)
    rel_key = f"matter_{matter_id}/{uuid.uuid4().hex}_{safe_name}"
    dest = get_storage_root() / rel_key
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)

    return {
        "file_key": rel_key,
        "file_hash": file_hash,
        "filename": safe_name,
        "bytes": len(content),
    }


def resolve_private_path(file_key: str) -> Path:
    """Resolve a stored file_key safely within the private storage root."""
    root = get_storage_root().resolve()
    target = (root / file_key).resolve()
    if not str(target).startswith(str(root)):
        raise ValueError("Invalid file key.")
    return target
