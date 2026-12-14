"""CORE-01/CORE-02: деталировка в заказ и совместный раскрой до цены."""

from __future__ import annotations

import pytest

from app.services.calc_engine import calculate_full_cost
from app.services.order_calc import calculate_order, product_from_result

MODULES = [
    {
        "type": "lower_base",
        "width_mm": 600,
        "height_mm": 820,
        "depth_mm": 560,
        "details": [
            {"width_mm": 596, "height_mm": 716, "material": "ЛДСП EGGER"},
            {"width_mm": 596, "height_mm": 100, "material": "ЛДСП EGGER"},
        ],
        "facades": [{"width_mm": 596, "height_mm": 716}],
    }
]
MATERIALS = {
    "ldsp": {"id": 1, "name": "ЛДСП EGGER", "price": 5600, "price_unit": "лист"},
    "facades": {"price": 6800},
    "edge": {"thickness": "0.8", "price": 50},
    "facades_type": "МДФ",
}
HARDWARE = {"hinges": {"price": 150}, "handles": {"price": 250}}


def _product():
    result = calculate_full_cost(
        MODULES, MATERIALS, HARDWARE, [], price_book={"hdf": 1380}
    )
    return product_from_result(result)


def test_product_carries_parts_and_sheet_prices() -> None:
    product = _product()
    assert product.parts, "деталировка не передана в заказ"
    assert product.sheet_prices.get("ЛДСП")
    assert product.sheet_sizes.get("ЛДСП")
    assert all(part.width_mm > 0 and part.height_mm > 0 for part in product.parts)


def test_joint_nesting_uses_sheets_not_sum_of_product_costs() -> None:
    product = _product()
    one = calculate_order([product])
    two = calculate_order([product, product])

    assert one.joint_nesting
    assert two.joint_nesting
    assert two.aggregate.material_cost < one.aggregate.material_cost * 2
    assert two.aggregate.material_cost == pytest.approx(
        sum(group.sheets_cost for group in two.joint_nesting), abs=0.01
    )
    assert all(group.sheets_cost > 0 for group in two.joint_nesting)
    assert all(
        group.parts_area_m2 <= group.sheet_area_m2 + 1e-6
        for group in two.joint_nesting
    )


def test_joint_nesting_separates_waste_and_remnant() -> None:
    product = _product()
    order = calculate_order([product, product])
    for group in order.joint_nesting:
        assert group.technological_waste_m2 >= 0
        assert group.remnant_area_m2 >= 0
        assert group.sheet_area_m2 == pytest.approx(
            group.parts_area_m2
            + group.technological_waste_m2
            + group.remnant_area_m2,
            abs=0.01,
        )
