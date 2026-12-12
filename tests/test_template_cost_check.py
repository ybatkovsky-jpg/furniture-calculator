"""Строгая проверка себестоимости: обязательные компоненты."""

from __future__ import annotations

from types import SimpleNamespace

from scripts.template_cost_check import validate_configuration


def _result(**overrides):
    breakdown = {
        "cost_price": 1000.0,
        "final_cash": 3000.0,
        "material_cost": 500.0,
        "edge_cost": 100.0,
        "facade_cost": 200.0,
        "hardware_cost": 200.0,
    }
    breakdown.update(overrides.pop("breakdown", {}))
    return SimpleNamespace(
        cost_breakdown=SimpleNamespace(**breakdown),
        warnings=overrides.pop("warnings", []),
        missing_prices=overrides.pop("missing_prices", []),
        can_issue_kp=overrides.pop("can_issue_kp", True),
    )


def _module(**overrides):
    base = {"facades": {"count": 1}, "drawers": {"count": 0}}
    base.update(overrides)
    return base


def test_complete_configuration_passes() -> None:
    problems, cost, cash, reasons = validate_configuration(_module(), _result())
    assert problems == []
    assert cost == 1000.0
    assert cash == 3000.0
    assert reasons == []


def test_zero_edge_is_problem() -> None:
    problems, *_ = validate_configuration(
        _module(), _result(breakdown={"edge_cost": 0})
    )
    assert "нулевая кромка" in problems


def test_doors_without_facade_cost_are_problem() -> None:
    problems, *_ = validate_configuration(
        _module(), _result(breakdown={"facade_cost": 0})
    )
    assert "нулевые фасады при дверях" in problems


def test_missing_handles_are_problem() -> None:
    problems, *_ = validate_configuration(
        _module(), _result(warnings=["Ручки не выбраны: укажите модель"])
    )
    assert "не выбраны обязательные ручки" in problems


def test_zero_cost_is_problem() -> None:
    problems, *_ = validate_configuration(
        _module(), _result(breakdown={"cost_price": 0, "final_cash": 0})
    )
    assert "нулевая стоимость" in problems
