"""Mechanical checks for citation quotations against their exact source text."""

from __future__ import annotations

import re
import unicodedata


def _normalize_quote(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = text.replace("…", "...").replace("–", "-").replace("—", "-")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def quote_occurs_in_source(quote: str, source_text: str) -> bool:
    """Return true only if a non-trivial normalized quote is in the given source."""
    normalized_quote = _normalize_quote(quote)
    compact_quote = re.sub(r"[^a-z0-9]", "", normalized_quote)
    if len(compact_quote) < 20:
        return False
    return normalized_quote in _normalize_quote(source_text)
