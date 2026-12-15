"""Таблица девяти недостающих закупочных позиций для менеджера."""

from __future__ import annotations

import json

from app.services.bazis_working_library import (
    LIBRARY_DIR,
    library_unpriced_sources,
)


def _data() -> dict:
    return json.loads(
        (LIBRARY_DIR / "MISSING_PURCHASE_TABLE_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )


def test_table_has_nine_rows_with_articles_quantities_and_sources():
    data = _data()
    assert data["positions"] == 9
    rows = data["rows"]
    assert len(rows) == 9
    assert {row["source"].replace(" | ", "\r") for row in rows} == set(
        library_unpriced_sources()
    )
    by_article = {row["article"]: row for row in rows}
    assert by_article["FZS"]["quantity"] == 81.0
    assert by_article["S-4x25"]["quantity"] == 16.0
    assert by_article["Gv-2x20"]["quantity"] == 15.0
    assert by_article["PL-D5x9"]["quantity"] == 32.0
    assert by_article["PG-D5x9"]["quantity"] == 24.0
    assert by_article["DS"]["quantity"] == 44.0
    assert by_article["KB93"]["quantity"] == 0.668
    assert by_article["PPG108G"]["quantity"] == 5.4158
    assert by_article["UCZMF"]["quantity"] == 4.0
    for row in rows:
        assert row["source_evidence"]
        assert row["source_short"]
        assert row["alternative_article"].startswith("ALT-")
        assert row["confirmed"] is False
        assert row["unit_price"] > 0
        assert row["same_quantity_all_tiers"] is True


def test_markdown_table_is_compact_and_marks_prices_as_alternative():
    text = (
        LIBRARY_DIR / "MISSING_PURCHASE_TABLE_2026-12-15.md"
    ).read_text(encoding="utf-8")
    assert "альтернатив" in text.lower()
    assert "не подтверждено" in text
    assert "purchase_confirmed" in text
    assert "4 130,21" in text
    assert text.count("| ") >= 9 * 8
