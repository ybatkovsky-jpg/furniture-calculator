"""REAL-KITCHEN-02: идентичности материалов, PriceMatch и классификация 106 строк."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.services.bazis_real_kitchen_a import estimate_contour_a
from app.services.bazis_real_kitchen_classification import (
    CATEGORIES,
    build_classification,
)
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.pricing_policy import coerce_policy

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "furniture.db"
pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="рабочая БД не входит в CI"
)


def _identities():
    catalog = load_project_catalog(DB)
    return catalog, build_material_identities(catalog)


def test_project_catalog_overlay_is_separate_from_working_db():
    catalog, data = _identities()
    item = next(row for row in catalog["ldsp"] if row["id"] == 302)
    assert item["thickness_mm"] == 16
    assert (item["sheet_width_mm"], item["sheet_height_mm"]) == (2800, 2070)
    assert item["grain_direction"] == "нет"
    facade = next(row for row in catalog["facades"] if row["id"] == 306)
    assert facade["thickness_mm"] == 18
    assert (facade["sheet_width_mm"], facade["sheet_height_mm"]) == (2800, 1220)
    # Рабочая БД не изменена: характеристики позиции 302 остались пустыми.
    connection = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        row = connection.execute(
            "select thickness_mm, sheet_width_mm, sheet_height_mm "
            "from price_items where id=302"
        ).fetchone()
    finally:
        connection.close()
    assert row == (None, None, None)
    assert data["summary"]["matches"] == 15


def test_material_identity_separates_design_constructive_and_article():
    _, data = _identities()
    by_id = {item["id"]: item for item in data["identities"]}
    body = by_id["mat:ncs:ldsp16"]
    assert body["design_material"] == r"Цвета\NCS\S2005-R10B"
    assert body["constructive_material"].startswith("ЛДСП 16 мм")
    assert body["procurement_article"] == "CAT-00302"
    assert body["design_thickness_mm"] == 16
    assert body["constructive_thickness_mm"] == 16
    facade = by_id["mat:ncs:facade19"]
    assert facade["design_thickness_mm"] == 19
    assert facade["constructive_thickness_mm"] == 18
    assert facade["procurement_article"] == "CAT-00306"
    assert "19" in facade["note"] and "18" in facade["note"]
    # Неподтверждённый бренд/декор не подменяется.
    assert by_id["mat:kronospan:ldsp16"]["status"] == "missing_price"
    assert by_id["mat:kronospan:ldsp16"]["price_item_id"] is None
    kit = by_id["hw:aventos:kit"]
    assert len(kit["component_names"]) == 3
    assert kit["procurement_article"] == "CAT-00366"
    assert len(data["matches"]) == 15
    assert all(match["grade"] == "confirmed" for match in data["matches"])


def test_contour_a_uses_price_match_for_full_estimate():
    catalog, data = _identities()
    row = estimate_contour_a(
        catalog, coerce_policy(None), matches=data["matches"]
    )
    assert row["financial"]["purchase_known"] > 70_000
    price_ids = {
        line["price_item_id"] for line in row["procurement"]["lines"]
    }
    assert {12, 13, 34, 124, 302, 305, 306, 366, 478, 493, 524, 525} <= price_ids
    facade_assignments = [
        assignment for assignment in row["assignments"]
        if assignment.get("role") == "facades"
        and assignment.get("assignment") == "price_match"
    ]
    assert facade_assignments
    assert all(
        assignment["design_material"] == r"Цвета\NCS\S2005-R10B"
        or "Kronospan" in assignment["design_material"]
        for assignment in facade_assignments
    )
    assert all(
        assignment.get("characteristic_note")
        for assignment in facade_assignments
    )
    kit_lines = [
        line for line in row["procurement"]["lines"]
        if "AVENTOS HK-XS" in str(line.get("source"))
    ]
    assert len(kit_lines) == 1
    assert float(kit_lines[0]["quantity"]) == 1.0
    assert row["hardware_normalization"]["source_positions"] == 13
    assert row["hardware_normalization"]["estimate_positions"] == 11
    # Ограничение листа стало явной строкой, а не скрытым отсутствием цены.
    assert any(
        item["reason"] == "sheet_format_too_small"
        for item in row["missing"]
    )
    assert row["source_accounting"]["complete"] is True
    assert row["source_accounting"]["units"] == 168


def test_all_106_source_rows_are_classified():
    data = build_classification()
    summary = data["summary"]
    assert summary["canonical_106_rows"] == 106
    assert summary["canonical_106_units"] == 196
    assert summary["extra_stoevaya_rows"] == 8
    assert summary["all_rows"] == 114
    assert summary["all_units"] == 206
    assert summary["canonical_by_category"] == {
        "мебель": 76,
        "технологическая деталь": 13,
        "оборудование": 9,
        "исключённый контекст": 8,
    }
    assert sum(summary["canonical_by_category"].values()) == 106
    assert set(data["categories"]) == set(CATEGORIES)
    canonical = [
        row for row in data["detail_rows"] if row["in_106_registry"]
    ]
    assert len(canonical) == 106
    assert all(row["category"] in CATEGORIES for row in canonical)
    assert len(data["hardware_rows"]) == 13
    assert sum(row["quantity"] for row in data["hardware_rows"]) == 174
