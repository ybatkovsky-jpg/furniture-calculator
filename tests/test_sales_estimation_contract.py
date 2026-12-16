"""Regression checks for the opt-in sales estimation contract."""
import pytest

from app.domain.bom import build_module_bom
from app.domain.cost_lines import build_cost_lines
from app.services.calc_engine import CalculationResult, _dict_to_recognized_module
from app.services.quantity_calc import calculate_quantities
from app.services.sales_estimate import (
    estimate_sales_kitchen,
    sales_contract_issues,
    to_engine_modules,
)


def _module():
    return {
        "id": "A", "kind": "lower_base",
        "width_mm": 800, "height_mm": 720, "depth_mm": 560,
        "fronts": [
            {"id": "D", "kind": "hinged", "width_mm": 796, "height_mm": 500},
            {"id": "R", "kind": "drawer", "width_mm": 796, "height_mm": 210},
        ],
        "filling_proposal": {"shelves": 0, "purpose": "storage"},
    }


def test_mixed_fronts_use_individual_sizes_and_no_extra_shelf():
    module = to_engine_modules([_module()])[0]
    assert module["sales_fronts"] == _module()["fronts"]
    assert module["sales_explicit_shelves"] is True
    assert module["shelves"] == 0
    bom = build_module_bom(module)
    assert not any(part.source_rule == "shelf" for part in bom.parts)
    assert not any(line.source == "shelves" for line in bom.lines)
    assert sorted(
        (part.width_mm, part.height_mm)
        for part in bom.parts
        if part.source_rule in {"facade", "drawer_facade"}
    ) == [(796, 210), (796, 500)]
    assert sorted(
        (line.width_mm, line.height_mm)
        for line in bom.lines if line.source in {"facade", "drawer"}
    ) == [(796, 210), (796, 500)]
    recognized = _dict_to_recognized_module(module)
    quantities = calculate_quantities(
        [recognized], materials=["AGT"], zone_type="Кухня"
    )
    assert quantities.facades_area_m2 == pytest.approx(796 * 710 / 1e6)
    with_shelf = {**module, "shelves": 1}
    q2 = calculate_quantities(
        [_dict_to_recognized_module(with_shelf)],
        materials=["AGT"], zone_type="Кухня",
    )
    assert q2.ldsp_area_m2 - quantities.ldsp_area_m2 == pytest.approx(0.8 * 0.56)


def test_diagnostic_result_cannot_release_kp(monkeypatch):
    module = _module()
    module["fronts"][1]["purpose_proposal"] = "cutlery"
    filling = {"modules": [module], "unresolved": []}
    monkeypatch.setattr(
        "app.services.sales_estimate.calculate_full_cost",
        lambda *args, **kwargs: CalculationResult(can_issue_kp=True),
    )
    result = estimate_sales_kitchen(
        [module], selected_materials={}, selected_hardware={},
        price_book={}, filling=filling,
    )
    assert result.can_issue_kp is False
    assert result.completeness["sales_status"] == "proposal_only"
    assert any("органайзер" in issue for issue in result.blocking_reasons)


def test_excess_front_area_detected():
    module = _module()
    module["fronts"][1]["height_mm"] = 720
    issues = sales_contract_issues({"modules": [module]})
    assert any("площадь фасадов превышает" in issue for issue in issues)


def _minimal_materials():
    return {
        "ldsp": {"name": "LAMARTY", "price": 5100, "price_unit": "лист"},
        "facades": {"name": "EVOGLOSS", "price": 1500, "price_unit": "м²"},
        "edge": {"name": "EGGER", "price": 34, "price_unit": "м", "thickness_mm": 0.8},
    }


def test_lift_front_uses_lift_mechanism_instead_of_hinges():
    module = {
        "id": "T1", "kind": "tall_fridge",
        "width_mm": 700, "height_mm": 2470, "depth_mm": 600,
        "fronts": [
            {"id": "T1_lift", "kind": "lift",
             "width_mm": 694, "height_mm": 567},
        ],
        "filling_proposal": {"shelves": 1, "purpose": "fridge_storage"},
    }
    engine = to_engine_modules([module])[0]
    quantities = calculate_quantities(
        [_dict_to_recognized_module(engine)],
        materials=["AGT"], zone_type="Кухня",
    )
    assert quantities.hinges_count == 0
    assert quantities.lift_mechanism_count == 1
    assert quantities.handles_count == 0
    result = build_cost_lines(
        quantities, _minimal_materials(),
        {
            "hinges": {"price": 357, "brand": "HETTICH"},
            "drawers": {"price": 1000},
            "handles": {"price": 550},
            "lift": {"id": 366, "name": "AVENTOS HK-XS", "price": 3869},
        },
        price_book={},
    )
    lift_line = next(line for line in result.lines if line.kind == "lift")
    assert lift_line.unit_price == 3869
    assert lift_line.amount == 3869
    assert not any(line.kind == "hinge" for line in result.lines)


def test_glass_front_uses_separate_frame_hinges():
    module = {
        "id": "U1", "kind": "upper_glass",
        "width_mm": 700, "height_mm": 720, "depth_mm": 350,
        "fronts": [
            {"id": "U1_d1", "kind": "hinged",
             "width_mm": 694, "height_mm": 714},
        ],
        "filling_proposal": {"shelves": 3, "purpose": "dishes"},
    }
    engine = to_engine_modules([module])[0]
    quantities = calculate_quantities(
        [_dict_to_recognized_module(engine)],
        materials=["AGT"], zone_type="Кухня",
    )
    assert quantities.hinges_count == 0
    assert quantities.glass_hinges_count == 3
    result = build_cost_lines(
        quantities, _minimal_materials(),
        {
            "hinges": {"price": 357, "brand": "HETTICH"},
            "glass_hinges": {"id": 363, "name": "Петля Блюм рамка", "price": 589},
            "drawers": {"price": 1000},
            "handles": {"price": 550},
        },
        price_book={},
    )
    line = next(
        line for line in result.lines
        if line.kind == "hinge" and "стеклянных" in line.name
    )
    assert line.unit_price == 589
    assert line.amount == 3 * 589
    assert not any(
        line.kind == "hinge" and "стеклянных" not in line.name
        for line in result.lines
    )


def test_cutlery_purpose_adds_organizer_line():
    module = _module()
    module["fronts"][1]["purpose_proposal"] = "cutlery"
    engine = to_engine_modules([module])[0]
    quantities = calculate_quantities(
        [_dict_to_recognized_module(engine)],
        materials=["AGT"], zone_type="Кухня",
    )
    assert quantities.cutlery_tray_count == 1
    result = build_cost_lines(
        quantities, _minimal_materials(),
        {
            "hinges": {"price": 357, "brand": "HETTICH"},
            "drawers": {"price": 1000},
            "handles": {"price": 550},
        },
        price_book={"cutlery_tray": 1200},
    )
    tray = next(line for line in result.lines if line.kind == "cutlery_tray")
    assert tray.amount == 1200
