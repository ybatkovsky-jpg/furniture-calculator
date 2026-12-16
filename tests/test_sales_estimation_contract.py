"""Regression checks for the opt-in sales estimation contract."""
import pytest

from app.domain.bom import build_module_bom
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
