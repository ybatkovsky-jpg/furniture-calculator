"""Запрос поставщику покрывает все альтернативные missing-позиции."""

from __future__ import annotations

import json
from pathlib import Path


def test_supplier_price_request_covers_all_missing_articles():
    report = json.loads(
        Path(
            "docs/bazis/working_library"
            "/SUPPLIER_PRICE_REQUEST_2026-12-16.json"
        ).read_text(encoding="utf-8")
    )
    rows = report["rows"]
    assert len(rows) == 9
    assert {row["article"] for row in rows} == {
        "ALT-FZS", "ALT-S-4x25", "ALT-Gv-2x20", "ALT-PL-D5x9",
        "ALT-PG-D5x9", "ALT-DS", "ALT-KB93", "ALT-PPG108G",
        "ALT-UCZMF",
    }
    for row in rows:
        assert row["unit"]
        assert row["reference_evidence"]
        assert row["confirmation_status"] == (
            "требуется счёт/подтверждение поставщика"
        )
        assert row["supplier_unit_price"] == ""
        assert any(
            row[project] > 0 for project in ("REAL-01", "REAL-02", "REAL-03")
        )
