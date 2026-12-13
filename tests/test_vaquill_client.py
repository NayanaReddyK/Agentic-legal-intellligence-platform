"""Unit tests for Vaquill API client normalization and configuration checks."""

from __future__ import annotations

from typing import Any

from app.rag import vaquill_client


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeClient:
    def __init__(self, payload: dict[str, Any], calls: list[tuple[str, dict[str, Any] | None]]) -> None:
        self._payload = payload
        self._calls = calls

    def __enter__(self) -> "_FakeClient":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get(self, url: str, headers: dict[str, str] | None = None, params: dict[str, Any] | None = None) -> _FakeResponse:
        self._calls.append((url, params))
        return _FakeResponse(self._payload)


def test_search_regulatory_documents_normalizes_hits(monkeypatch) -> None:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_test_key")
    calls: list[tuple[str, dict[str, Any] | None]] = []
    payload = {
        "items": [
            {
                "documentId": 21665,
                "sourceId": "mca.circulars",
                "sourceLabel": "Circulars",
                "publisherId": "mca",
                "publisherLabel": "MCA",
                "title": "General Circular No. 30/2014 - Related Party Transactions",
                "referenceNo": "General Circular No. 30/2014",
                "publishedAt": "2014-07-17",
                "sourceUrl": "https://www.mca.gov.in/example",
                "excerpt": "Clarification on matters relating to Related Party Transactions.",
            },
            {
                "documentId": 999,
                "sourceId": "bombay-hc.tenders",
                "publisherId": "bombay-hc",
                "publisherLabel": "Bombay HC",
                "title": "Unrelated tender",
                "excerpt": "Should be filtered out",
            },
        ]
    }
    monkeypatch.setattr(vaquill_client.httpx, "Client", lambda timeout=20.0: _FakeClient(payload, calls))

    hits = vaquill_client.search_regulatory_documents("related party transaction", limit=3)
    assert len(hits) == 1
    assert hits[0]["id"] == "vaquill_reg_21665"
    assert hits[0]["meta"]["act"] == "MCA Circulars"
    assert hits[0]["meta"]["section"] == "General Circular No. 30/2014"
    assert hits[0]["meta"]["source_url"] == "https://www.mca.gov.in/example"


def test_search_cases_normalizes_hits(monkeypatch) -> None:
    monkeypatch.setenv("VAQUILL_API_KEY", "vq_test_key")
    calls: list[tuple[str, dict[str, Any] | None]] = []
    payload = {
        "data": [
            {
                "caseId": "DLHC010575162005",
                "title": "FIITZEE LTD. Vs BRILLIANT TUTORIALS (P.) LTD.",
                "court": {"name": "High Court of Delhi"},
                "decisionDate": "2011-02-28",
                "caseNumber": "661 of 2005",
                "disposition": "DISMISSED",
                "snippet": "The negative agreement between the employer and the employee...",
            }
        ]
    }
    monkeypatch.setattr(vaquill_client.httpx, "Client", lambda timeout=30.0: _FakeClient(payload, calls))

    hits = vaquill_client.search_cases("restraint of trade", limit=2)
    assert len(hits) == 1
    assert hits[0]["id"] == "vaquill_case_DLHC010575162005"
    assert hits[0]["meta"]["act"] == "High Court of Delhi"
    assert hits[0]["meta"]["year"] == "2011"
    assert "negative agreement" in hits[0]["text"]
