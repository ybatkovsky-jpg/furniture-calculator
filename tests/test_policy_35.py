"""Финансовая политика REAL-KITCHEN-02: 35%, доставка 10 000, безнал 1,10."""

import pytest

from app.config import settings
from app.services.cost_calc import calculate_cost


def test_financial_policy_is_35_percent() -> None:
    assert settings.profit_rate == 0.35
    assert settings.delivery_fee_client == 10_000
    assert settings.noncash_markup == 1.10


def test_cost_lines_sum_to_subtotal_and_delivery_once() -> None:
    cost = calculate_cost(
        material_cost=49_550,
        edge_cost=5_149.23,
        facade_cost=60_713.13,
        hardware_cost=24_907,
    )
    assert cost.cost_price == 49_550 + 5_149.23 + 60_713.13 + 24_907
    assert cost.subtotal == (
        cost.cost_price
        + cost.manufacturing
        + cost.installation
        + cost.measurement
        + cost.design
        + cost.overhead
        + cost.risk_reserve
    )
    assert cost.final_cash == cost.total_base_cash + 10_000
    assert cost.final_noncash == pytest.approx(cost.total_base_cash * 1.10 + 10_000, abs=0.01)
