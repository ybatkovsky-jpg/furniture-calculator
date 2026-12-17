"""Этап 12: полнота комплектации, совместимость ящиков и общий раскрой."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from app.domain.cost_lines import build_cost_lines
from app.services.calc_engine import _shared_ldsp_facade_material
from app.services.image_analyzer import RecognizedModule
from app.services.quantity_calc import MaterialQuantities, calculate_quantities
from app.services.sales_drawer_selection import (
    apply_drawer_selections,
    select_drawer_systems,
)
from app.services.sales_estimate import estimate_sales_kitchen
from app.services.sales_manual_order import estimate_manual_order
from app.web.server import DB_PATH

HAS_PRICE_DB = Path(DB_PATH).is_file()


def _materials():
    return {
        "ldsp": {
            "name": "LAMARTY", "brand": "LAMARTY", "price": 5100,
            "price_unit": "лист", "thickness_mm": 16,
            "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "facades": {
            "name": "EVOGLOSS", "brand": "EVOGLOSS", "price": 6800,
            "price_unit": "лист", "thickness_mm": 18,
            "sheet_width_mm": 2800, "sheet_height_mm": 1220,
        },
        "edge": {
            "name": "EGGER 0,8*19", "brand": "EGGER", "price": 34,
            "price_unit": "м", "thickness_mm": 0.8,
        },
    }


def _hardware():
    return {
        "hinges": {"name": "Петли", "brand": "HETTICH", "price": 357},
        "glass_hinges": {"name": "Петля рамки", "price": 170},
        "handles": {"name": "Ручка", "price": 550},
        "drawers": {"name": "Ящик", "price": 1600},
        "lift": {"name": "Подъёмник", "price": 3869},
    }


def _lines_for(quantities, price_book):
    return build_cost_lines(
        quantities, _materials(), _hardware(), price_book=price_book
    )


def test_upper_glass_counts_aluminum_frame_and_missing_price_stays():
    module = RecognizedModule(
        type="upper_glass", width=700, depth=350, height=720,
        has_glass=True, facades={"count": 2, "type": "glass"},
        shelves=3, shelf_kind="glass",
    )
    quantities = calculate_quantities(
        [module], "", [], zone_type="Кухня",
    )
    assert quantities.aluminum_frame_m > 0
    assert quantities.aluminum_frame_profiles >= 1

    priced = _lines_for(quantities, {"aluminum_frame_profile": 1400})
    frame_lines = [
        line for line in priced.lines if line.kind == "aluminum_frame"
    ]
    assert len(frame_lines) == 1
    assert frame_lines[0].quantity == quantities.aluminum_frame_profiles
    assert frame_lines[0].amount == quantities.aluminum_frame_profiles * 1400

    unpriced = _lines_for(quantities, {})
    missing_line = next(
        line for line in unpriced.lines if line.kind == "aluminum_frame"
    )
    assert missing_line.price_source == "missing"
    assert any("Алюминиевая рамка" in item for item in unpriced.missing)


def test_metal_frame_and_internal_drawers_are_visible_without_price():
    module = RecognizedModule(
        type="lower_base", width=600, depth=560, height=820,
        facades={"count": 1, "type": "doors"},
    )
    quantities = calculate_quantities(
        [module], "", [], zone_type="Столовая",
        metal_frame=True, internal_drawers=4,
    )
    assert quantities.metal_frame_count == 1
    assert quantities.drawers_internal_count == 4

    priced = _lines_for(
        quantities,
        {"metal_frame": 12000, "drawers_internal": 9000},
    )
    metal = next(line for line in priced.lines if line.kind == "metal_frame")
    internal = next(
        line for line in priced.lines if line.kind == "drawer_internal"
    )
    assert metal.amount == 12000
    assert internal.quantity == 4
    assert internal.amount == 4 * 9000

    unpriced = _lines_for(quantities, {})
    assert any("Металлокаркас" in item for item in unpriced.missing)
    assert any("Ящик внутренний" in item for item in unpriced.missing)


def test_plinth_corners_are_counted_and_priced_separately():
    module = RecognizedModule(
        type="lower_base", width=600, depth=560, height=820,
        facades={"count": 1, "type": "doors"},
    )
    quantities = calculate_quantities([module], "", [], zone_type="Кухня")
    assert quantities.plinth_strips == 1
    assert quantities.plinth_corners == 2

    priced = _lines_for(quantities, {"plinth": 1500, "plinth_corner": 250})
    corner = next(
        line for line in priced.lines
        if line.kind == "fastener" and "Уголок цоколя" in line.name
    )
    assert corner.quantity == 2
    assert corner.amount == 500

    unpriced = _lines_for(quantities, {"plinth": 1500})
    assert any("Уголок цоколя" in item for item in unpriced.missing)


def test_shared_cutting_requires_same_decor_thickness_and_format():
    def item(**changes):
        base = {
            "id": None, "name": "ЛДСП ТОМЛЕСДРЕВ белый",
            "brand": "ТОМЛЕСДРЕВ", "price": 3600.0, "price_unit": "лист",
            "thickness_mm": 16, "sheet_width_mm": 2800,
            "sheet_height_mm": 2070,
        }
        base.update(changes)
        return base

    same = {"ldsp": item(), "facades": item(name="ЛДСП ТОМЛЕСДРЕВ белый (фасады)")}
    assert _shared_ldsp_facade_material(same) == "ЛДСП"
    for changed in (
        {"name": "ЛДСП ТОМЛЕСДРЕВ дуб"},
        {"thickness_mm": 18},
        {"sheet_width_mm": 2750},
        {"sheet_height_mm": 1830},
    ):
        materials = {"ldsp": item(), "facades": item(**changed)}
        assert _shared_ldsp_facade_material(materials) is None


def _drawer_module(depth=560, width=594, height=176.2, purpose="general_storage"):
    return [{
        "id": "D", "depth_mm": depth,
        "fronts": [{
            "id": "D_r1", "kind": "drawer",
            "width_mm": width, "height_mm": height,
            "purpose_proposal": purpose,
        }],
    }]


def _drawer_catalog(**changes):
    row = {
        "id": 99001, "article": "TEST-DRAWER", "name": "Тестовый ящик h=116 мм с доводчиком",
        "brand": "TEST", "category": "Ящики", "is_complete_kit": True,
        "kit_scope": "drawer_system", "unit_price": 1000.0, "unit": "шт",
        "compatibility": {},
    }
    row.update(changes)
    return {"rows": [row]}


def test_depth_300_uses_only_system_with_confirmed_mounting_depth():
    catalog = _drawer_catalog(depth_mm=300, max_load_kg=30)
    selections = select_drawer_systems(
        _drawer_module(depth=300), tier="standard", catalog=catalog
    )
    assert selections["D_r1"]["status"] == "selected"
    assert selections["D_r1"]["checks"]["module_depth_mm"] == 300

    # Реальный каталог не содержит подтверждённой системы с монтажной
    # глубиной ≤ 300 мм: позиция остаётся unresolved, цену не подменяем.
    real = select_drawer_systems(
        _drawer_module(depth=300), tier="standard"
    )
    assert real["D_r1"]["status"] == "unresolved"
    assert real["D_r1"]["price"] == 0.0
    assert any(
        "монтажной глубины" in reason for reason in real["D_r1"]["reasons"]
    )


def test_drawer_selection_requires_soft_close_and_load_capacity():
    no_soft_close = _drawer_catalog(
        name="Тестовый ящик h=116 мм", compatibility={}
    )
    assert select_drawer_systems(
        _drawer_module(), tier="standard", catalog=no_soft_close
    )["D_r1"]["status"] == "unresolved"

    low_load = _drawer_catalog(depth_mm=560, max_load_kg=20)
    assert select_drawer_systems(
        _drawer_module(purpose="pots"), tier="standard", catalog=low_load
    )["D_r1"]["status"] == "unresolved"

    high_load = _drawer_catalog(depth_mm=560, max_load_kg=50)
    assert select_drawer_systems(
        _drawer_module(purpose="pots"), tier="standard", catalog=high_load
    )["D_r1"]["status"] == "selected"


def test_drawer_selection_checks_width_and_depth_metadata():
    narrow = _drawer_catalog(depth_mm=560, max_width_mm=400)
    assert select_drawer_systems(
        _drawer_module(width=594), tier="standard", catalog=narrow
    )["D_r1"]["status"] == "unresolved"

    deep_only = _drawer_catalog(depth_mm=450)
    assert select_drawer_systems(
        _drawer_module(depth=300), tier="standard", catalog=deep_only
    )["D_r1"]["status"] == "unresolved"


@pytest.mark.skipif(not HAS_PRICE_DB, reason="нет локальной БД прайса")
def test_missing_component_price_is_reported_in_unresolved():
    payload = {
        "room_type": "storage",
        "material": "lamarty_evogloss",
        "options": {"metal_frame": True},
        "modules": [{
            "type": "open", "width": 1200, "height": 700, "depth": 300,
            "doors": 0, "drawers": 0, "shelves": 1, "opening": "hinged",
        }],
    }
    variant = estimate_manual_order(payload)["variants"]["standard"]
    assert any("Металлокаркас" in item for item in variant["missing_prices"])
    assert any(
        isinstance(item, dict)
        and item.get("field") == "price"
        and "Металлокаркас" in str(item.get("item") or "")
        for item in variant["unresolved"]
    )


def _sales_materials():
    return {
        "ldsp": {
            "name": "LAMARTY", "brand": "LAMARTY", "price": 5100,
            "price_unit": "лист", "thickness_mm": 16,
            "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "facades": {
            "name": "EVOGLOSS", "brand": "EVOGLOSS", "price": 6800,
            "price_unit": "лист", "thickness_mm": 18,
            "sheet_width_mm": 2800, "sheet_height_mm": 1220,
        },
        "edge": {
            "name": "EGGER 0,8*19", "brand": "EGGER", "price": 34,
            "price_unit": "м", "thickness_mm": 0.8,
        },
    }


def _sales_drawer_module(module_id, depth, fronts=1):
    return {
        "id": module_id,
        "kind": "drawer_base",
        "width_mm": 600,
        "height_mm": 700,
        "depth_mm": depth,
        "fronts": [
            {
                "id": f"{module_id}_r{index}",
                "kind": "drawer",
                "width_mm": 594,
                "height_mm": 694,
                "purpose_proposal": "general_storage",
            }
            for index in range(1, fronts + 1)
        ],
        "filling_proposal": {
            "shelves": 0,
            "purpose": "general_storage",
        },
    }


def _estimate_drawers(modules, tier, *, selection_applied):
    filled = deepcopy(modules)
    selections = select_drawer_systems(filled, tier=tier)
    if selection_applied:
        apply_drawer_selections(filled, selections)
    result = estimate_sales_kitchen(
        deepcopy(filled),
        selected_materials=_sales_materials(),
        selected_hardware={
            "hinges": {"brand": "HETTICH", "price": 357},
            "handles": {"price": 550},
            "drawers": {"name": "Ящики", "price": 4875},
        },
        price_book={},
        zone_type="Столовая",
        filling={"modules": filled, "unresolved": []},
    )
    return result, selections


@pytest.mark.parametrize("tier", ("standard", "premium", "vip"))
def test_unresolved_drawers_keep_spec_rows_and_zero_cost_all_tiers(tier):
    modules = [_sales_drawer_module("D", 300, fronts=4)]
    result, selections = _estimate_drawers(
        modules, tier, selection_applied=True
    )
    assert len(selections) == 4
    assert all(
        selection["status"] == "unresolved"
        and selection["price"] == 0.0
        for selection in selections.values()
    )
    drawer_lines = [line for line in result.lines if line.kind == "drawer"]
    assert len(drawer_lines) == 1
    line = drawer_lines[0]
    assert line.quantity == 4
    assert line.unit_price == 0
    assert line.amount == 0
    assert line.price_source == "missing"
    assert "unresolved" in line.reason
    assert "глубина корпуса 300 мм" in line.reason
    assert result.missing_prices
    assert any("подобрано 0 из 4" in item for item in result.missing_prices)
    assert any(
        "глубина корпуса 300 мм" in item for item in result.missing_prices
    )
    assert not any(line.unit_price == 4875 for line in result.lines)

    baseline, _ = _estimate_drawers(
        modules, tier, selection_applied=False
    )
    generic = next(
        line for line in baseline.lines
        if line.kind == "drawer" and line.unit_price == 4875
    )
    assert generic.quantity == 4
    assert generic.amount == 4 * 4875
    assert result.cost_breakdown.cost_price == pytest.approx(
        baseline.cost_breakdown.cost_price - 4 * 4875,
        abs=0.01,
    )


@pytest.mark.parametrize("tier", ("standard", "premium", "vip"))
def test_partial_drawer_selection_prices_only_matched_boxes_all_tiers(tier):
    modules = [
        _sales_drawer_module("M", 560),
        _sales_drawer_module("D", 300),
    ]
    result, selections = _estimate_drawers(
        modules, tier, selection_applied=True
    )
    matched = selections["M_r1"]
    unresolved = selections["D_r1"]
    assert matched["status"] == "selected"
    assert matched["price"] > 0
    assert unresolved["status"] == "unresolved"
    assert unresolved["price"] == 0.0
    assert any(
        "глубина корпуса 300 мм" in reason
        for reason in unresolved["reasons"]
    )

    drawer_lines = [line for line in result.lines if line.kind == "drawer"]
    selected_line = next(
        line for line in drawer_lines if line.price_source == "selected"
    )
    missing_line = next(
        line for line in drawer_lines if line.price_source == "missing"
    )
    assert selected_line.amount == pytest.approx(matched["price"])
    assert missing_line.quantity == 1
    assert missing_line.unit_price == 0
    assert missing_line.amount == 0
    assert "глубина корпуса 300 мм" in missing_line.reason
    assert sum(line.quantity for line in drawer_lines) == 2
    assert any("подобрано 1 из 2" in item for item in result.missing_prices)
    assert not any(line.unit_price == 4875 for line in result.lines)

    baseline, _ = _estimate_drawers(
        modules, tier, selection_applied=False
    )
    assert result.cost_breakdown.cost_price == pytest.approx(
        baseline.cost_breakdown.cost_price - 2 * 4875 + matched["price"],
        abs=0.01,
    )


def test_partial_drawer_quantities_leave_residual_missing_row():
    quantities = MaterialQuantities(
        drawers_count=4,
        drawer_systems=[{
            "id": 1, "sku": "TEST", "name": "System",
            "quantity": 1, "price": 1000,
        }],
    )
    result = build_cost_lines(quantities, {}, {})
    drawer_lines = [line for line in result.lines if line.kind == "drawer"]
    assert len(drawer_lines) == 2
    selected_line = next(
        line for line in drawer_lines if line.price_source == "selected"
    )
    missing_line = next(
        line for line in drawer_lines if line.price_source == "missing"
    )
    assert selected_line.amount == 1000
    assert missing_line.quantity == 3
    assert missing_line.unit_price == 0
    assert missing_line.amount == 0
    assert "unresolved" in missing_line.reason
    assert not result.can_issue_kp
    assert any("подобрано 1 из 4" in issue for issue in result.missing)


def test_normal_contour_still_uses_common_drawer_price():
    quantities = MaterialQuantities(drawers_count=2)
    result = build_cost_lines(
        quantities,
        _materials(),
        {"drawers": {"name": "Ящики", "price": 1600}},
    )
    drawer_lines = [line for line in result.lines if line.kind == "drawer"]
    assert len(drawer_lines) == 1
    assert drawer_lines[0].quantity == 2
    assert drawer_lines[0].unit_price == 1600
    assert drawer_lines[0].amount == 3200
