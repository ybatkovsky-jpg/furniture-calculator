"""Правила продажного MVP загружаются из архива/прайса и подключены к filling."""

from __future__ import annotations

from app.services.sales_filling import propose_kitchen_filling
from app.services.sales_rules import (
    company_filling_defaults,
    load_hardware_catalog,
    load_sales_rules,
)


def _front(fid: str, height_mm: float, kind: str = "hinged") -> dict:
    return {
        "id": fid, "kind": kind, "width_mm": 400, "height_mm": height_mm,
    }


def test_company_hinge_bands_and_shelf_defaults_are_connected() -> None:
    rules = load_sales_rules()
    assert rules["hinge_policy"]["height_bands"][0]["quantity"] == 2
    assert rules["hinge_policy"]["soft_close"] is True
    defaults = company_filling_defaults()
    assert defaults["shelf_defaults"]["lower_base"] == 1
    assert defaults["shelf_defaults"]["upper_glass"] == 3

    rows = [{
        "id": "A", "kind": "upper_base",
        "width_mm": 800, "height_mm": 720, "depth_mm": 350,
        "fronts": [
            _front("F1", 700), _front("F2", 1000), _front("F3", 1267),
        ],
    }]
    result = propose_kitchen_filling(rows)
    fronts = result["modules"][0]["fronts"]
    assert [f["hardware_requirements"][0]["quantity"] for f in fronts] == [2, 3, 4]
    assert all(
        f["hardware_requirements"][0]["manufacturer_confirmation_required"]
        for f in fronts
    )
    assert result["modules"][0]["filling_proposal"]["shelves"] == 1
    assert result["modules"][0]["filling_proposal"]["shelf_source"] == "caller_company_default"


def test_hardware_catalog_has_kits_and_guides_without_double_count() -> None:
    catalog = load_hardware_catalog()
    rows = catalog["rows"]
    assert rows
    kits = [row for row in rows if row["is_complete_kit"]]
    guides = [row for row in rows if row["category"] == "Направляющие"]
    assert kits
    assert guides
    assert all(row["kit_scope"] != "drawer_system" for row in guides)
    assert any("доводчик" in row["name"].lower() for row in rows if row["category"] == "Петли")
