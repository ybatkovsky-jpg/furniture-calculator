"""Аудит каталога: проверки единиц и обязательных полей."""

from __future__ import annotations

from scripts.catalog_audit import audit_item


def _item(**overrides):
    base = {
        "category": "ЛДСП",
        "internal_id": "CAT-00001",
        "sku": "SKU-1",
        "brand": "EGGER",
        "price_unit": "лист",
        "unit_price": 6000,
        "sheet_width_mm": 2750,
        "sheet_height_mm": 1830,
        "thickness_mm": 16,
    }
    base.update(overrides)
    return base


def test_valid_sheet_has_no_issues() -> None:
    assert audit_item(_item()) == []


def test_missing_sku_and_brand() -> None:
    issues = audit_item(_item(sku="", brand=""))
    assert "missing_sku" in issues
    assert "missing_brand" in issues


def test_sheet_without_format_is_flagged() -> None:
    issues = audit_item(_item(sheet_width_mm=None, sheet_height_mm=None))
    assert "missing_sheet_size" in issues


def test_edge_without_thickness_is_flagged() -> None:
    issues = audit_item(
        _item(category="Кромка", price_unit="м", thickness_mm=None, unit_price=30)
    )
    assert "missing_edge_thickness" in issues


def test_hinges_sold_by_meter_are_flagged() -> None:
    issues = audit_item(_item(category="Петли", price_unit="м", unit_price=200))
    assert "piece_sold_by_length" in issues
    assert "unit_not_allowed" in issues


def test_countertop_without_length_is_flagged() -> None:
    issues = audit_item(
        _item(category="Столешницы", price_unit="м", unit_price=12000, pack_size=None)
    )
    assert "countertop_length_unknown" in issues


def test_nonpositive_price_is_flagged() -> None:
    issues = audit_item(_item(unit_price=0))
    assert "nonpositive_price" in issues
