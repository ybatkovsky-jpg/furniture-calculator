"""Этап 3: подбор библиотеки, блокировка и деталировка из B3D."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.bazis_auto_pipeline import (
    assembly_specs,
    order_from_confirmed_recognition,
    plan_order,
)

ROOT = Path(__file__).resolve().parents[1]


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_confirmed_order_selects_exact_library_constructions():
    order = _load(ROOT / "tests/fixtures/auto_order_confirmed.json")
    plan = plan_order(order)
    assert plan["buildable"] is True
    assert plan["status"] == "ready_for_assembly"
    selected = {
        row["module_id"]: row["selected_construction_id"]
        for row in plan["modules"]
    }
    assert selected == {
        "M1": "L1", "M2": "L3", "M3": "L4", "M4": "U1",
    }
    specs = assembly_specs(plan)
    assert [spec["x"] for spec in specs] == [0.0, 700.0, 1300.0, 2300.0]


def test_unconfirmed_recognition_cannot_start_automatic_assembly():
    modules = [
        {"id": "M1", "type": "lower_base", "width": 700,
         "height": 820, "depth": 560}
    ]
    try:
        order_from_confirmed_recognition(
            "ORDER-X", modules, confirmed=False
        )
    except ValueError as exc:
        assert "не подтверждено" in str(exc)
    else:
        raise AssertionError("неподтверждённый заказ должен блокироваться")


def test_silent_substitution_is_blocked_until_manager_approves():
    module = {
        "id": "M1", "type": "lower_base",
        "width": 700, "height": 820, "depth": 560,
        "facades": {"count": 2, "type": "doors"},
        "original_construction": "PRO100-CUSTOM",
    }
    blocked = plan_order({
        "order_id": "SUBST-01", "confirmed": True,
        "modules": [module],
    })
    assert blocked["buildable"] is False
    assert blocked["modules"][0]["status"] == "blocked_substitution_not_approved"
    assert blocked["modules"][0]["selected"] is None
    assert "замена исходной конструкции" in blocked["blocking"][0]

    approved = plan_order({
        "order_id": "SUBST-01", "confirmed": True,
        "modules": [{
            **module,
            "substitution_approved": True,
            "substitution_reason": "подтверждено менеджером",
        }],
    })
    assert approved["buildable"] is True
    selected = approved["modules"][0]
    assert selected["selected_construction_id"] == "L1"
    assert selected["substitution"]["approved"] is True
    assert selected["substitution"]["to"] == "L1"


def test_confirmed_recognition_maps_types_to_universal_catalog():
    modules = [
        {"id": "M1", "type": "upper_base", "width": 700,
         "height": 720, "depth": 350,
         "facades": {"count": 2, "type": "glass"}},
        {"id": "M2", "type": "penal", "width": 700,
         "height": 2470, "depth": 600},
        {"id": "M3", "type": "lower_base", "width": 600,
         "height": 820, "depth": 560,
         "facades": {"count": 0}, "drawers": {"count": 4}},
    ]
    order = order_from_confirmed_recognition(
        "ORDER-X", modules, confirmed=True
    )
    assert [row["type"] for row in order["modules"]] == [
        "upper_glass", "tall_fridge", "lower_drawers",
    ]
    assert order["confirmed"] is True


def test_order_without_exact_construction_is_blocked_with_options():
    order = _load(ROOT / "tests/fixtures/auto_order_blocked.json")
    plan = plan_order(order)
    assert plan["buildable"] is False
    assert plan["status"] == "blocked"
    assert len(plan["blocking"]) == 2
    for row in plan["modules"]:
        assert row["selected"] is None
        assert row["options"]
        assert all(
            option["type"] == row["type"] for option in row["options"]
        )
    blocked = _load(
        ROOT / "docs/bazis/working_library/orders"
        / "ORDER-AUTO-02" / "ORDER-AUTO-02_RESULT.json"
    )
    assert blocked["status"] == "blocked"
    assert blocked["client_price_allowed"] is False
    assert blocked["detailing_source"] is None
    assert blocked["options"]


def test_actual_assembly_detailing_comes_from_extracted_b3d():
    folder = (
        ROOT / "docs/bazis/working_library/orders" / "ORDER-AUTO-01"
    )
    result = _load(folder / "ORDER-AUTO-01_RESULT.json")
    trees = _load(folder / "ORDER-AUTO-01_TREE.json")
    assert result["status"] == "assembled"
    assert result["detailing_source"] == "assembled_b3d_tree"
    assert result["client_price_allowed"] is False
    assert result["b3d_file"].endswith(".b3d")
    assert (
        ROOT / "docs/bazis/working_library"
        / result["b3d_file"].replace("\\", "/")
    ).is_file()
    assert set(trees) == {"M1", "M2", "M3", "M4"}
    geometry = result["geometry"]
    assert geometry["total_panels"] == 61
    assert geometry["profile_panel_count"] == 5
    assert geometry["billable_panel_count"] == 56
    assert geometry["estimate_panel_count"] == 56
    assert geometry["consistency"] is True
    products = result["estimate"]["specification"]["products"]
    assert len(products) == 4
    assert sum(
        len(product["panels"]) for product in products
    ) == geometry["estimate_panel_count"]
    assert result["estimate"]["procurement"]["lines"]
    assert result["estimate"]["client_price"]["available"] is False
    # Имена деталей сметы должны встречаться в дереве, извлечённом из B3D.
    tree_names = {
        panel["name"]
        for tree in trees.values() for panel in tree["panels"]
    }
    spec_names = {
        panel["name"]
        for product in products for panel in product["panels"]
    }
    assert spec_names <= tree_names
