"""Контур A REAL-KITCHEN-02: точная деталировка PRO100 → эталонная смета."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from app.services.bazis_real_kitchen_a import (
    build_source_spec,
    coverage,
    detail_role,
    estimate_contour_a,
    load_detail_registry,
    load_source_hardware,
    missing_summary,
    source_accounting,
)
from app.services.pricing_policy import coerce_policy

ROOT = Path(__file__).resolve().parents[1]


def exact_catalog() -> dict[str, list[dict]]:
    """Тестовый прайс, где есть все точно совпадающие позиции."""
    registry = load_detail_registry()
    catalog: dict[str, list[dict]] = {
        "ldsp": [], "facades": [], "hdf": [],
        "hinges": [], "drawers": [], "handles": [], "accessories": [],
    }
    item_id = 1000
    for material in sorted({row["material"] for row in registry["rows"]}):
        roles = {
            detail_role(row) for row in registry["rows"]
            if row["material"] == material
        }
        for role in sorted(roles, key=str):
            if role == "ldsp":
                catalog["ldsp"].append({
                    "id": item_id, "name": material, "category": "ЛДСП",
                    "unit_price": 5100, "price_unit": "лист",
                    "thickness_mm": 16, "sheet_width_mm": 2800,
                    "sheet_height_mm": 2070, "grain_direction": "нет",
                    "sku": f"A-{item_id}", "is_active": 1,
                    "requires_manual_price": 0,
                })
                item_id += 1
            elif role == "facades":
                catalog["facades"].append({
                    "id": item_id, "name": material, "category": "Фасады",
                    "unit_price": 9000, "price_unit": "м²",
                    "thickness_mm": 19, "sku": f"A-{item_id}",
                    "is_active": 1, "requires_manual_price": 0,
                })
                item_id += 1
            elif role == "hdf":
                catalog["hdf"].append({
                    "id": item_id, "name": material, "category": "ХДФ",
                    "unit_price": 1380, "price_unit": "лист",
                    "thickness_mm": 3, "sheet_width_mm": 2800,
                    "sheet_height_mm": 2070, "grain_direction": "нет",
                    "sku": f"A-{item_id}", "is_active": 1,
                    "requires_manual_price": 0,
                })
                item_id += 1
    for row in load_source_hardware():
        catalog["accessories"].append({
            "id": item_id, "name": row["name"], "category": "Фурнитура",
            "unit_price": 100, "price_unit": "шт", "sku": f"H-{item_id}",
            "is_active": 1, "requires_manual_price": 0,
        })
        item_id += 1
    catalog["accessories"].append({
        "id": item_id,
        "name": (
            "AVENTOS HK-XS: комплект (силовой механизм + крепление "
            "фасада + крепление корпуса)"
        ),
        "category": "Фурнитура", "unit_price": 100, "price_unit": "шт",
        "sku": f"H-{item_id}", "is_active": 1, "requires_manual_price": 0,
    })
    return catalog


def test_registry_is_exact_168_source_details():
    registry = load_detail_registry()
    inventory = json.loads(
        (ROOT / "docs" / "bazis" / "real_kitchen_02" / "source_inventory.json")
        .read_text(encoding="utf-8")
    )
    assert registry["totals"] == {
        "rows": 81, "units": 168, "area_m2": 43.6949,
        "extra_rows": 8, "extra_units": 10,
    }
    assert registry["totals"]["area_m2"] == inventory["details"]["furniture_area_m2"]
    assert registry["totals"]["units"] == inventory["details"]["furniture_units"]
    cov = coverage(registry)
    assert cov["roles"]["ldsp"]["units"] == 97
    assert cov["roles"]["facades"]["units"] == 17
    assert cov["roles"]["hdf"]["units"] == 9
    assert cov["units"] == 168
    # 8 строк «Стоевая» не теряются молча: они вне 168-реестра и ждут технолога.
    assert len(registry["extra_rows"]) == 8
    assert sum(row["quantity"] for row in registry["extra_rows"]) == 10


def test_spec_preserves_exact_material_quantities_and_units():
    registry = load_detail_registry()
    spec = build_source_spec(registry)
    product = spec.products[0]
    assert len(product["panels"]) == 81
    assert sum(panel["quantity"] for panel in product["panels"]) == 168
    assert any(panel["edges"] for panel in product["panels"])
    assert all(
        panel["edges"] == []
        for panel in product["panels"]
        if detail_role(
            next(row for row in registry["rows"]
                 if row["row_id"] == panel["source_path"])
        ) == "hdf"
    )
    by_id = {panel["source_path"]: panel for panel in product["panels"]}
    assert by_id["PRO100-001"]["material"] == registry["rows"][0]["material"]
    hardware = product["extra_materials"]
    assert len(hardware) == 11
    assert any("AVENTOS HK-XS" in row["name"] for row in hardware)


def test_contour_a_prices_exact_source_without_tier_substitution():
    row = estimate_contour_a(exact_catalog(), coerce_policy(None))
    assert row["contour"] == "A"
    assert row["selection_policy"] == "exact_source_name_only"
    assert row["financial"]["purchase_known"] > 0
    units = Counter(
        (line["role"], line["unit"])
        for line in row["procurement"]["lines"]
    )
    assert units[("ldsp", "лист")] >= 1
    assert units[("facades", "м²")] >= 1
    assert units[("hdf", "лист")] >= 1
    assert units[("accessories", "шт")] == 11
    assert row["source_accounting"] == {
        "rows": 81, "units": 168, "accounted_rows": 81,
        "accounted_units": 168, "unaccounted_rows": [], "complete": True,
    }
    assert row["complete"] is False
    # Кромка рассчитана геометрическим правилом; для точного тестового
    # прайса без позиций кромки она остаётся missing, а не нулём.
    assert any(
        "Кромка" in str(item.get("source") or "")
        and item.get("reason") in (
            "no_exact_price_match", "no_tier_material",
            "edge_dimensions_unverified", "missing_price",
        )
        for item in row["missing"]
    )
    # Тонкие цветные детали и профили не классифицируются как ЛДСП.
    assert any(
        item["reason"] == "material_identity_missing"
        for item in row["missing"]
    )


def test_contour_a_does_not_substitute_absent_exact_material():
    empty: dict[str, list[dict]] = {
        "ldsp": [], "facades": [], "hdf": [],
        "hinges": [], "drawers": [], "handles": [], "accessories": [],
    }
    row = estimate_contour_a(empty, coerce_policy(None))
    assert row["procurement"]["lines"] == []
    assert row["financial"]["purchase_known"] == 0
    sources = " ".join(str(item.get("source")) for item in row["missing"])
    assert "Kronospan" in sources
    assert "NCS" in sources
    assert row["client_price"]["status"] == "blocked"


def test_contour_a_estimate_is_reproducible_and_all_units_accounted():
    first = estimate_contour_a(exact_catalog(), coerce_policy(None))
    second = estimate_contour_a(exact_catalog(), coerce_policy(None))
    assert first["financial"] == second["financial"]
    assert first["procurement"]["lines"] == second["procurement"]["lines"]
    assert first["missing"] == second["missing"]
    accounting = source_accounting(load_detail_registry(), first)
    assert accounting["complete"] is True
    assert accounting["accounted_units"] == 168
    assert missing_summary(first)
