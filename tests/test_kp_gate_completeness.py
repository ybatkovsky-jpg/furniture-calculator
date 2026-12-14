"""REC-01 и этап 4: блокировка КП при неполной конструкции/раскрое."""

from __future__ import annotations

from app.services.calc_engine import calculate_full_cost
from app.services.order_calc import calculate_order, product_from_result


def _materials() -> dict:
    return {
        "ldsp": {"name": "EGGER", "price": 6000, "price_unit": "лист"},
        "facades": {"name": "ПВХ", "price": 10000, "price_unit": "м²"},
        "edge": [{"name": "Кромка 0.8", "thickness_mm": 0.8, "price": 34}],
    }


def _hardware(*, hinges: bool = True, handles: bool = True) -> dict:
    result: dict = {}
    if hinges:
        result["hinges"] = {"price": 200, "brand": "FIRMAX"}
    if handles:
        result["handles"] = {"price": 500}
    return result


def _module(width: int = 600, *, shelves: int = 1) -> dict:
    return {
        "type": "lower_base",
        "width": width,
        "depth": 560,
        "height": 820,
        "quantity": 1,
        "shelves": shelves,
        "facades": {"count": 1, "type": "doors"},
    }


def _price_book() -> dict:
    return {
        "hdf": 1530,
        "confirmat": 2,
        "adjustable_feet": 50,
        "countertop": 3000,
        "plinth": 500,
    }


def test_unplaced_part_blocks_kp() -> None:
    result = calculate_full_cost(
        [_module(width=3000, shelves=5)],
        _materials(),
        _hardware(),
        [],
        zone_type="Гостиная",
        price_book=_price_book(),
    )
    assert result.parts_nesting is not None
    assert result.parts_nesting.unplaced
    assert result.can_issue_kp is False
    assert any("не размещены" in reason for reason in result.blocking_reasons)


def test_missing_hinges_blocks_kp() -> None:
    result = calculate_full_cost(
        [_module()],
        _materials(),
        _hardware(hinges=False),
        [],
        zone_type="Кухня",
        price_book=_price_book(),
    )
    assert result.can_issue_kp is False
    assert any("петли" in reason.lower() for reason in result.blocking_reasons)


def test_complete_module_passes_gate() -> None:
    result = calculate_full_cost(
        [_module()],
        _materials(),
        _hardware(),
        [],
        zone_type="Кухня",
        price_book=_price_book(),
    )
    assert result.can_issue_kp is True, result.blocking_reasons


def test_order_inherits_product_blocking() -> None:
    result = calculate_full_cost(
        [_module(width=3000, shelves=5)],
        _materials(),
        _hardware(),
        [],
        zone_type="Гостиная",
        price_book=_price_book(),
    )
    order = calculate_order([product_from_result(result)])
    assert order.can_issue_kp is False
    assert order.blocking_reasons
