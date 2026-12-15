"""Универсальный каталог типов и отсутствие привязки к IDs L1…T1."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.bazis_type_catalog import (
    build_type_catalog,
    find_candidates,
)
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    library_tree_to_spec,
)


def test_type_catalog_is_derived_from_library_not_fixed_ids():
    catalog = build_type_catalog()
    assert len(catalog["constructions"]) == 8
    assert {
        "lower_base", "lower_oven", "lower_drawers", "lower_sink",
        "upper_glass", "upper", "tall_fridge",
    } <= set(catalog["types"])
    for entry in catalog["types"].values():
        assert entry["constructions"]
        assert entry["allowed_dimensions_mm"]
        assert entry["allowed_operations"]
        assert all(
            name for name in entry["constructions"]
        )
    source = Path(
        "app/services/bazis_working_library.py"
    ).read_text(encoding="utf-8")
    assert "HARDWARE_RULES" not in source
    assert 'module_id == "L3"' not in source
    assert '"L1":' not in source
    assert '"T1":' not in source


def test_type_catalog_finds_exact_and_flags_unallowed_resize():
    catalog = build_type_catalog()
    exact = find_candidates(catalog, {
        "type": "lower_base", "width": 700, "height": 820, "depth": 560,
    })
    assert exact[0]["construction_id"] == "L1"
    assert exact[0]["status"] == "exact"
    drawers = find_candidates(catalog, {
        "type": "lower_drawers", "width": 600, "height": 820, "depth": 560,
    })
    assert drawers[0]["construction_id"] == "L3"
    assert drawers[0]["status"] == "exact"
    wider = find_candidates(catalog, {
        "type": "lower_sink", "width": 1100, "height": 820, "depth": 560,
    })
    assert wider[0]["construction_id"] == "L4"
    assert wider[0]["status"] == "adaptable"
    blocked = find_candidates(catalog, {
        "type": "lower_base", "width": 650, "height": 820, "depth": 560,
    })
    assert blocked[0]["status"] == "blocked"
    assert any("width_mm" in reason for reason in blocked[0]["delays"])


def test_tandem_purchase_rule_depends_on_geometry_not_module_id():
    raw = json.loads(
        (LIBRARY_DIR / "raw" / "final_all_modules.json").read_text(
            encoding="utf-8"
        )
    )
    tree = raw["items"]["L3"]
    spec = library_tree_to_spec(
        tree, "X9", project_name="ORDER-TEST", construction_id="C-X9"
    )
    product = spec.products[0]
    assert product["article"] == "C-X9"
    assert "ORDER-TEST" in product["name"]
    assert spec.project["name"].startswith("ORDER-TEST")
    tandem = [
        row for row in product["extra_materials"]
        if row.get("code") == "TANDEM500"
    ]
    assert len(tandem) == 1
    assert tandem[0]["quantity"] == 4
    assert tandem[0]["cad_source"] == "X9"
