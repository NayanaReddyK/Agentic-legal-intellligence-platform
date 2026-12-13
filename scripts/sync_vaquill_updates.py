"""Scheduled/on-demand sync of Indian statute & regulatory change feeds from Vaquill AI."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.rag import vaquill_client

OUTPUT_PATH = Path(__file__).resolve().parents[1] / "corpus" / "change_feed.json"


def sync_changes(limit: int = 20) -> dict:
    """Fetch recent Indian legislation and regulatory changes from Vaquill API."""
    if not vaquill_client.is_configured():
        raise RuntimeError("VAQUILL_API_KEY is not configured.")

    act_changes = vaquill_client._get("/api/v1/in/changes", params={"limit": limit}, timeout=20.0)
    reg_changes = vaquill_client._get("/api/v1/in/reg/changes", params={"limit": limit}, timeout=20.0)

    snapshot = {
        "synced_at": datetime.now(timezone.utc).isoformat(),
        "legislation_changes": act_changes,
        "regulatory_changes": reg_changes,
    }
    OUTPUT_PATH.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return {
        "synced_at": snapshot["synced_at"],
        "output_path": str(OUTPUT_PATH),
    }


if __name__ == "__main__":
    print(json.dumps(sync_changes(), indent=2))
