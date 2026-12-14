"""STO-05: владелец веб-расчёта сохраняется в web_quotes."""

from __future__ import annotations

import asyncio
import uuid

from app.services.web_quote_store import load_web_quote, save_web_quote


def test_owner_roundtrip() -> None:
    quote_id = f"owner-{uuid.uuid4().hex[:8]}"
    saved = asyncio.run(
        save_web_quote(
            quote_id,
            {"quote": {"totals": {}}, "modules": [], "owner": "alice"},
        )
    )
    assert saved is True
    loaded = asyncio.run(load_web_quote(quote_id))
    assert loaded is not None
    assert loaded["owner"] == "alice"
