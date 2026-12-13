"""Optional PII redaction before sending document text to external language models."""

from __future__ import annotations

import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Mask common Indian personal/financial identifiers and return (redacted_text, counts)."""
    counts: dict[str, int] = {}
    patterns = (
        ("email", _EMAIL_RE, "[REDACTED_EMAIL]"),
        ("pan", _PAN_RE, "[REDACTED_PAN]"),
        ("aadhaar", _AADHAAR_RE, "[REDACTED_AADHAAR]"),
        ("phone", _PHONE_RE, "[REDACTED_PHONE]"),
        ("ifsc", _IFSC_RE, "[REDACTED_IFSC]"),
    )
    out = text
    for key, pat, repl in patterns:
        out, n = pat.subn(repl, out)
        if n:
            counts[key] = n
    return out, counts


def redact_clauses(clauses: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return a shallow-copied clause list with PII masked in each clause's text."""
    total: dict[str, int] = {}
    redacted: list[dict[str, Any]] = []
    for c in clauses:
        copy = dict(c)
        new_text, counts = redact_text(str(copy.get("text") or ""))
        copy["text"] = new_text
        for k, v in counts.items():
            total[k] = total.get(k, 0) + v
        redacted.append(copy)
    return redacted, total
