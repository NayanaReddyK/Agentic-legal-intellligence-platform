"""Mechanical checks for citation quotations against their exact source text."""

from __future__ import annotations

import re
import unicodedata


def _normalize_quote(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = text.replace("…", "...").replace("–", "-").replace("—", "-")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# Whitespace, hyphens and soft hyphens only: line-wrap hyphenation and spacing such as
# "compen- sation" or "may be"/"maybe" match, but any change of letters, digits or punctuation does not.
_SPACING_RE = re.compile("[\\s\\-\u00ad\u2010\u2011]+")


def _without_spacing(text: str) -> str:
    return _SPACING_RE.sub("", _normalize_quote(text))


def _strip_delimiters(quote: str) -> str:
    """Drop quotation marks the model wraps around a quote (and a JSON-style trailing comma)."""
    return (quote or "").strip().rstrip(",").strip().strip("\"'\u201c\u201d\u2018\u2019").strip()


def quote_occurs_in_source(quote: str, source_text: str) -> bool:
    """Return true only if a non-trivial normalized quote is in the given source."""
    quote = _strip_delimiters(quote)
    normalized_quote = _normalize_quote(quote)
    compact_quote = re.sub(r"[^a-z0-9]", "", normalized_quote)
    if len(compact_quote) < 20:
        return False
    return _without_spacing(quote) in _without_spacing(source_text)
