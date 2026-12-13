"""Client for Vaquill AI's Indian primary-law, regulatory, and case-law REST API."""

from __future__ import annotations

import os
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv("VAQUILL_BASE_URL", "https://api.vaquill.ai").rstrip("/")
DEFAULT_TIMEOUT = 25.0


def get_api_key() -> str:
    return os.getenv("VAQUILL_API_KEY", "").strip()


def is_configured() -> bool:
    return bool(get_api_key())


def _headers() -> dict[str, str]:
    key = get_api_key()
    if not key:
        raise RuntimeError("VAQUILL_API_KEY is not configured.")
    return {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }


def _get(path: str, *, params: dict[str, Any] | None = None, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    url = f"{BASE_URL}{path}"
    with httpx.Client(timeout=timeout) as client:
        resp = client.get(url, headers=_headers(), params=params)
        resp.raise_for_status()
        return resp.json()


def get_credit_balance() -> dict[str, Any]:
    """Return the account's live credit balance (0 credits)."""
    return _get("/api/v1/in/credits/balance", timeout=10.0)


def search_regulatory_documents(
    query: str,
    *,
    limit: int = 3,
    publisher_ids: tuple[str, ...] = ("mca", "sebi", "rbi", "ibbi", "cci"),
) -> list[dict[str, Any]]:
    """Search Vaquill's Indian regulatory corpus (MCA, SEBI, RBI, IBBI, CCI)."""
    if not is_configured() or not query.strip():
        return []

    params: dict[str, Any] = {"q": query.strip(), "limit": max(1, min(limit, 10))}
    data = _get("/api/v1/in/reg/documents", params=params, timeout=20.0)
    items = data.get("items") or []

    hits: list[dict[str, Any]] = []
    allowed = {p.casefold() for p in publisher_ids} if publisher_ids else set()
    for item in items:
        pub_id = str(item.get("publisherId") or "").casefold()
        if allowed and pub_id and pub_id not in allowed:
            continue
        doc_id = item.get("documentId")
        title = str(item.get("title") or "Regulatory document").strip()
        ref_no = str(item.get("referenceNo") or "").strip()
        pub_label = str(item.get("publisherLabel") or pub_id.upper() or "Regulator").strip()
        src_label = str(item.get("sourceLabel") or item.get("docType") or "Regulatory").strip()
        published_at = str(item.get("publishedAt") or "").strip()
        excerpt = str(item.get("excerpt") or "").strip()
        text = excerpt or f"{title} ({ref_no})" if ref_no else title

        hits.append({
            "id": f"vaquill_reg_{doc_id}",
            "text": text,
            "distance": None,
            "meta": {
                "act": f"{pub_label} {src_label}".strip(),
                "year": published_at[:4] if published_at else "",
                "section": ref_no or str(doc_id or ""),
                "title": title,
                "source_url": str(item.get("sourceUrl") or ""),
                "source_publisher": f"{pub_label} (via Vaquill API)",
                "source_warning": (
                    "Retrieved live from Vaquill Indian Regulatory API. "
                    + ("Full document body not archived; verify against sourceUrl." if not excerpt else "")
                ).strip(),
                "published_at": published_at,
                "vaquill_source_id": str(item.get("sourceId") or ""),
            },
        })
    return hits[:limit]


def search_cases(query: str, *, limit: int = 3) -> list[dict[str, Any]]:
    """Search Vaquill's Supreme Court and 25 High Courts judgment index."""
    if not is_configured() or not query.strip():
        return []

    params: dict[str, Any] = {"q": query.strip(), "limit": max(1, min(limit, 5))}
    data = _get("/api/v1/in/cases/search", params=params, timeout=30.0)
    rows = data.get("data") or []

    hits: list[dict[str, Any]] = []
    for row in rows:
        case_id = str(row.get("caseId") or "").strip()
        title = str(row.get("title") or "Judgment").strip()
        court = row.get("court") or {}
        court_name = str(court.get("name") or "Indian Court").strip()
        decision_date = str(row.get("decisionDate") or "").strip()
        case_number = str(row.get("caseNumber") or case_id).strip()
        disposition = str(row.get("disposition") or "").strip()
        snippet = str(row.get("snippet") or "").strip()
        if not snippet:
            continue

        hits.append({
            "id": f"vaquill_case_{case_id}",
            "text": snippet,
            "distance": None,
            "meta": {
                "act": court_name,
                "year": decision_date[:4] if decision_date else "",
                "section": case_number,
                "title": title,
                "source_url": "",
                "source_publisher": f"{court_name} (via Vaquill API)",
                "source_warning": (
                    f"Judgment snippet from Vaquill API (decisionDate: {decision_date or 'unknown'}, "
                    f"disposition: {disposition or 'unknown'}). Subsequent appellate treatment is not verified."
                ),
                "case_id": case_id,
                "decision_date": decision_date,
                "disposition": disposition,
            },
        })
    return hits[:limit]
