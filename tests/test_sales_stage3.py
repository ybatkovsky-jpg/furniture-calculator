"""Проверки этапа 3 sales-MVP: закупка, ящики и контроль A/B.

Артефакты зафиксированы в docs/sales_rules; тест не требует рабочей БД.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.domain.cost_lines import build_cost_lines
from app.services.quantity_calc import MaterialQuantities
from app.services.sales_drawer_selection import (
    compatibility_note,
    select_drawer_systems,
)

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = (
    ROOT / "docs" / "sales_rules"
    / "SALES_MVP_STAGE3_EXPERIMENT_2026-12-16.json"
)


def _experiment():
    return json.loads(EXPERIMENT.read_text(encoding="utf-8"))


def _module(front_height=176.2):
    return [{
        "id": "L3", "depth_mm": 560,
        "fronts": [
            {
                "id": f"L3_r{index}", "kind": "drawer",
                "width_mm": 594, "height_mm": front_height,
                "purpose_proposal": purpose,
            }
            for index, purpose in enumerate(
                ("cutlery", "pots", "dry_goods", "large_utensils"), 1,
            )
        ],
    }]


def test_drawer_system_187_193_incompatible_with_176_2_front():
    modules = _module(176.2)
    note = compatibility_note(176.2)
    assert "187" in " ".join(note) and "193" in " ".join(note)
    assert "несовместимы" in " ".join(note)
    for tier in ("standard", "premium", "vip"):
        selections = select_drawer_systems(modules, tier=tier)
        assert len(selections) == 4
        height = 176.2
        for selection in selections.values():
            assert selection["status"] == "selected"
            assert selection["height_mm"] <= height - 3.0
            assert selection["height_mm"] not in {187.0, 193.0}
            assert selection["sku"]
            assert selection["manufacturer_confirmation_required"] is True
    standard = select_drawer_systems(modules, tier="standard")
    assert standard["L3_r1"]["height_mm"] == 116.0
    assert standard["L3_r2"]["height_mm"] == 167.0
    premium = select_drawer_systems(modules, tier="premium")
    assert all(
        item["height_mm"] == 139.0 for item in premium.values()
    )
    vip = select_drawer_systems(modules, tier="vip")
    assert all(item["height_mm"] == 144.0 for item in vip.values())


def test_per_front_drawer_and_ventilation_cost_lines():
    quantities = MaterialQuantities(
        drawers_count=2,
        drawer_systems=[
            {"id": 1, "sku": "S1", "name": "System shallow",
             "price": 1000.0, "quantity": 1.0},
            {"id": 2, "sku": "S2", "name": "System deep",
             "price": 2000.0, "quantity": 1.0},
        ],
        ventilation_grille_count=1,
    )
    result = build_cost_lines(
        quantities,
        {
            "ldsp": {"name": "L", "price": 5100, "price_unit": "лист"},
            "facades": {"name": "F", "price": 1500, "price_unit": "м²"},
            "edge": {"name": "E", "price": 34, "price_unit": "м"},
        },
        {"handles": {"price": 550}},
        price_book={"ventilation_grille": 1000},
    )
    drawers = [line for line in result.lines if line.kind == "drawer"]
    assert len(drawers) == 2
    assert {line.name for line in drawers} == {"System shallow", "System deep"}
    assert sum(line.amount for line in drawers) == 3000.0
    assert not any(line.name == "Ящики" for line in drawers)
    ventilation = next(
        line for line in result.lines if "вентиляции" in line.name.lower()
    )
    assert ventilation.amount == 1000.0


def test_scenario_a_reproduces_history_within_five_percent():
    data = _experiment()
    a = data["scenario_a"]
    assert a["historical_self_cost"] == 123763.0
    assert abs(a["deviation_percent"]) <= 5.0
    assert a["within_5_percent"] is True
    assert abs(a["cash_deviation_percent"]) <= 5.0
    assert a["line_sum_matches_cost_price"] is True
    assert a["line_sum"] == a["cost_price"] == 123763.0
    kinds = {line["kind"] for line in a["lines"]}
    assert {"ldsp", "edge", "facade", "hinge", "drawer", "led",
            "countertop", "fastener"} <= kinds
    assert sum(1 for line in a["lines"] if line["kind"] == "ldsp") >= 2
    assert any(
        "алюминиевый фасад" in line["name"].lower()
        for line in a["lines"]
    )
    assert any(
        "вентиляции" in line["name"].lower() and line["quantity"] == 2
        for line in a["lines"]
    )


def test_scenario_b_has_full_procurement_and_rational_filling():
    data = _experiment()
    b = data["scenario_b"]["tiers"]
    assert all(data["checks"].values())
    assert b["standard"]["missing_prices"] == []
    assert b["standard"]["line_sum_matches_cost_price"] is True
    assert b["standard"]["line_sum"] == b["standard"]["cost_price"]
    assert b["standard"]["filling"]["unresolved"] == []
    assert b["standard"]["cost_price"] > 0
    assert (
        b["standard"]["cost_price"]
        < b["premium"]["cost_price"]
        < b["vip"]["cost_price"]
    )
    names = [line["name"].lower() for line in b["standard"]["lines"]]
    kinds = {line["kind"] for line in b["standard"]["lines"]}
    assert any("алюминиевый фасад" in name for name in names)
    assert any("вентиляции" in name for name in names)
    assert any("профиль для подсветки" in name for name in names)
    assert any("лоток для столовых приборов" in name for name in names)
    assert not any("столешниц" in name for name in names)
    assert "glass" not in kinds
    assert "countertop" not in kinds
    assert {"ldsp", "hdf", "edge", "facade", "hinge", "drawer",
            "lift", "gola", "led", "fastener", "cutlery_tray",
            "drying_rack", "hygienic_mat"} <= kinds
    # Полки не растут от Стандарта к VIP.
    assert {
        json.dumps(b[tier]["shelves"], sort_keys=True)
        for tier in ("standard", "premium", "vip")
    } == {json.dumps(b["standard"]["shelves"], sort_keys=True)}
    # Выбор ящиков — по каждому фасаду и с проверкой высоты.
    for tier in ("standard", "premium", "vip"):
        selections = b[tier]["drawer_selections"]
        assert len(selections) == 4
        assert all(
            item["status"] == "selected"
            and item["height_mm"] <= 176.2 - 3.0
            and item["height_mm"] not in {187.0, 193.0}
            for item in selections.values()
        )
