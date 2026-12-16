"""Независимый расчёт этапа 4, универсальность и ручной Web-ввод."""

from __future__ import annotations

import json
from pathlib import Path

from app.domain.cost_lines import build_cost_lines
from app.services.image_analyzer import RecognizedModule
from app.services.quantity_calc import calculate_quantities

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = (
    ROOT / "docs" / "sales_rules"
    / "SALES_MVP_STAGE4_EXPERIMENT_2026-12-16.json"
)


def _data():
    return json.loads(EXPERIMENT.read_text(encoding="utf-8"))


def test_independent_a_uses_automatic_quantities_within_five_percent():
    data = _data()
    a = data["independent_a"]
    assert a["status"] == "independent_automatic_calculation"
    assert a["historical_quantities_used_as_input"] is False
    assert abs(a["deviation_percent"]) <= 5.0
    assert a["within_5_percent"] is True
    assert abs(a["cash_deviation_percent"]) <= 5.0
    assert a["finance"]["line_total_matches_cost_price"] is True
    assert a["finance"]["line_total"] == a["finance"]["cost_price"]
    assert a["design_material_assignment"]
    assert a["computed_quantities"]["hinged_doors"] > 0
    assert a["computed_quantities"]["drawer_fronts"] == 4
    assert a["computed_quantities"]["lift_mechanisms"] == 1
    # Готовые короба Tandem не режутся повторно из листов ЛДСП.
    assert a["covered_by_drawer_systems"]
    assert not any(
        item["material"] in {"tomlesdrev", "extravert", "evogloss", "hdf"}
        and item["row_id"] in {
            row["row_id"] for row in a["covered_by_drawer_systems"]
        }
        for item in a["design_material_assignment"]
    )
    kinds = {line["kind"] for line in a["lines"]}
    assert {"ldsp", "hdf", "edge", "facade", "hinge", "drawer",
            "lift", "gola", "led", "fastener", "cutlery_tray",
            "drying_rack", "hygienic_mat", "countertop"} <= kinds
    assert sum(1 for line in a["lines"] if line["kind"] == "ldsp") >= 2
    assert a["edge_m"]["tomlesdrev_0.8"] > 0
    assert a["edge_m"]["evogloss_mdf_1.0"] > 0


def test_import_check_is_not_called_accuracy_proof():
    data = _data()
    check = data["import_arithmetic_check"]
    assert "не доказательство" in check["renamed_role"]
    assert check["source"] == "stage3 scenario_a"


def test_three_other_orders_are_supported_without_real_kitchen_gate():
    data = _data()
    orders = data["three_orders"]
    assert set(orders) == {"kitchen", "wardrobe", "cabinet"}
    for order in orders.values():
        assert order["missing_prices"] == []
        assert order["lines"]
        assert order["cost_price"] > 0
        assert abs(order["line_total"] - order["cost_price"]) <= 0.02
        assert all(
            "алюминиевый фасад" not in line["name"].lower()
            for line in order["lines"]
        )
    assert "hanging_long" in orders["wardrobe"]["purpose_counts"]
    assert "documents" in orders["cabinet"]["purpose_counts"]
    assert orders["kitchen"]["room_type"] == "kitchen"
    assert all(data["universal_checks"].values())


def test_unresolved_requirements_are_not_removed_because_price_exists():
    data = _data()
    reference = data["rational_reference"]
    assert reference["unresolved"]
    assert reference["statuses"]["compatibility_confirmed"] is False
    assert reference["statuses"]["price_confirmed"] is True
    selections = reference["drawer_selections"]
    assert selections
    for selection in selections.values():
        assert selection["stage"] == "candidate_selected"
        assert selection["compatibility_status"] == "unconfirmed"
        assert selection["price_status"] == "confirmed"
        assert selection["stages"]["proposed"] is True
        assert selection["stages"]["candidate_selected"] is True
        assert selection["stages"]["compatibility_confirmed"] is False
        assert selection["manufacturer_confirmation_required"] is True


def test_glass_shelves_are_counted_by_construction_not_as_ldsp():
    module = RecognizedModule(
        type="upper_base", width=700, depth=350, height=720,
        shelves=3, shelf_kind="glass", has_glass=True,
        facades={"count": 1, "type": "glass"},
        sales_fronts=[{"kind": "hinged", "width_mm": 694, "height_mm": 714,
                       "material": "glass"}],
        sales_explicit_shelves=True,
    )
    quantities = calculate_quantities([module], "", ["AGT"], zone_type="Кухня")
    assert quantities.glass_shelves_area_m2 > 0
    result = build_cost_lines(
        quantities,
        {
            "ldsp": {"name": "L", "price": 5100, "price_unit": "лист"},
            "facades": {"name": "F", "price": 1500, "price_unit": "м²"},
            "edge": {"name": "E", "price": 34, "price_unit": "м"},
        },
        {"hinges": {"price": 357, "brand": "HETTICH"},
         "glass_hinges": {"price": 150}, "handles": {"price": 550}},
        price_book={"glass_shelf": 2500},
    )
    shelf = next(
        line for line in result.lines if line.name == "Стеклянные полки"
    )
    assert shelf.unit_price == 2500
    assert shelf.amount > 0
