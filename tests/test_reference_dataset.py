"""Расширенный эталонный датасет: состав, обезличивание, источники."""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "reference_dataset.json"


def _dataset() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_dataset_has_at_least_20_items_and_three_levels() -> None:
    data = _dataset()
    assert data["counts"]["total"] >= 20
    assert data["counts"]["level_A"] > 0
    assert data["counts"]["level_B"] > 0
    assert data["counts"]["level_C"] > 0
    assert data["counts"]["total"] == len(data["items"])


def test_ids_are_unique_and_anonymized() -> None:
    data = _dataset()
    ids = [item["id"] for item in data["items"]]
    assert len(ids) == len(set(ids))
    text = json.dumps(data, ensure_ascii=False)
    for marker in ("Olga_project", "docs/pro100", "\\", "/", ".xlsx", ".sto"):
        assert marker not in text


def test_every_item_has_source_and_unknown_reasons() -> None:
    for item in _dataset()["items"]:
        assert item["source"]
        assert isinstance(item["sources"], dict)
        assert isinstance(item["unknown_reason"], dict)


def test_level_fields_are_confirmed_or_explicitly_unknown() -> None:
    for item in _dataset()["items"]:
        if item["level"] == "A":
            assert item["area_m2"] is not None
            assert item["panel_rows"] is not None
            assert item["unknown_reason"]["doors"]
        elif item["level"] == "B":
            assert item["cost_price"] is not None
            assert item["cash"] is not None
            assert item["unknown_reason"]["width_mm"]
        elif item["level"] == "C":
            if item["width_mm"] is None and item["doors"] is None:
                assert item["confirmed"] is False
                assert item["unknown_reason"]["width_mm"]
                assert item["unknown_reason"]["doors"]
            else:
                assert item["confirmed"] is True
            assert item["unknown_reason"]["materials"]


def test_no_auto_recognized_values_are_marked_confirmed_without_source() -> None:
    for item in _dataset()["items"]:
        for field, source in (item.get("sources") or {}).items():
            if source is None:
                continue
            assert item.get(field) is not None or item.get(field) == 0
