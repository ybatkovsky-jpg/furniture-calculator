"""Продажный filling использует существующее расчётное ядро."""

from __future__ import annotations

from app.services.sales_estimate import (
    estimate_sales_kitchen,
    to_engine_modules,
)


def test_sales_filling_is_adapted_without_second_financial_engine() -> None:
    rows = [{
        "id": "A", "kind": "upper_base",
        "width_mm": 800, "height_mm": 720, "depth_mm": 350,
        "fronts": [{
            "id": "F1", "kind": "hinged",
            "width_mm": 400, "height_mm": 700,
        }],
    }]
    module = {
        **rows[0],
        "filling_proposal": {"shelves": 1, "purpose": "dishes"},
    }
    adapted = to_engine_modules([module])
    assert adapted[0]["type"] == "upper_base"
    assert adapted[0]["facades"]["count"] == 1
    assert adapted[0]["shelves"] == 1

    result = estimate_sales_kitchen(rows)
    assert result.cost_breakdown.cost_price > 0
    assert result.lines
