"""CORE-03/CORE-04/FIN-01: единое финансовое ядро и строки КП."""

from __future__ import annotations

import pytest

from app.domain.estimate import build_estimate
from app.services.calc_engine import calculate_full_cost
from app.services.calculation_persist import quote_from_result
from app.services.cost_calc import DiscountInfo, calculate_cost
from app.services.order_calc import OrderProduct, calculate_order, product_from_result
from app.services.order_export import order_lines, product_total
from app.services.pricing_policy import PricingPolicy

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
    "ldsp": {"id": 1, "name": "ЛДСП EGGER", "price": 5600},
    "facades": {"price": 6800},
    "edge": {"thickness": "0.8", "price": 50},
}
HARDWARE = {"hinges": {"price": 150}}


def _result(discount: DiscountInfo | None = None, policy: PricingPolicy | None = None):
    return calculate_full_cost(
        MODULES,
        MATERIALS,
        HARDWARE,
        [],
        discount_info=discount,
        settings=policy or PricingPolicy(),
        price_book={},
    )


def test_full_cost_and_order_totals_are_identical() -> None:
    """CORE-04: один заказ — один финальный расчёт на всех путях."""
    policy = PricingPolicy()
    result = _result(policy=policy)
    order = calculate_order([product_from_result(result)], policy=policy)

    for field in ("cost_price", "subtotal", "profit", "installation", "total_base_cash"):
        assert getattr(order.aggregate, field) == pytest.approx(
            getattr(result.cost_breakdown, field), abs=0.01
        )
    assert order.final_cash == pytest.approx(result.cost_breakdown.final_cash, abs=0.01)
    assert order.final_noncash == pytest.approx(
        result.cost_breakdown.final_noncash, abs=0.01
    )


def test_measurement_is_counted_once_in_order() -> None:
    """CORE-04: замер входит в общий расчёт ровно один раз."""
    policy = PricingPolicy()
    result = _result(policy=policy)
    product = product_from_result(result)
    order = calculate_order([product, product], policy=policy)

    assert order.aggregate.measurement == 2500
    assert order.measurement == 2500
    assert order.final_cash == pytest.approx(
        order.aggregate.total_base_cash + order.delivery, abs=0.01
    )


def test_order_lines_sum_equals_final_with_discount_and_bonus() -> None:
    """CORE-03: сумма строк КП равна final_cash, скидка и бонус видны."""
    discount = DiscountInfo(
        discount_type="percent",
        discount_value=10,
        designer_bonus_enabled=True,
        designer_bonus_rate=0.10,
    )
    result = _result(discount=discount)
    order = calculate_order([product_from_result(result)], discount=discount)

    rows = order_lines(order)
    assert rows[-1]["name"] == "ИТОГО"
    assert sum(row["amount"] for row in rows[:-1]) == pytest.approx(
        order.final_cash, abs=0.01
    )
    names = {row["name"] for row in rows}
    assert "Скидка" in names
    assert "Бонус дизайнера" in names


def test_order_lines_sum_equals_final_without_discount() -> None:
    order = calculate_order([product_from_result(_result())])
    rows = order_lines(order)
    assert sum(row["amount"] for row in rows[:-1]) == pytest.approx(
        order.final_cash, abs=0.01
    )


def test_product_total_includes_all_ten_components() -> None:
    """FIN-04: Excel-строка изделия — все 10 компонентов, а не 4."""
    product = OrderProduct(
        id="P1", name="Тумба",
        material_cost=1000, edge_cost=100, facade_cost=500,
        hardware_cost=200, glass_cost=300, lighting_cost=50,
        countertop_cost=400, accessories_cost=60, fastener_cost=70,
    )
    assert product_total(product) == 2680


def test_tax_uses_full_cost_tech_director_and_delivery_income() -> None:
    """FIN-01: налоговая база — после полной себестоимости и выплат."""
    cost = calculate_cost(material_cost=100_000)
    # final 331 619; subtotal 243 743; внутренняя доставка 6 500; техдиректор 4 753.
    assert cost.final_cash == pytest.approx(331_619, abs=1)
    assert cost.tax_base == pytest.approx(76_623, abs=1)
    assert cost.tax_usn == pytest.approx(11_493.45, abs=0.01)
    assert cost.net_profit == pytest.approx(65_129.55, abs=0.02)


def test_internal_delivery_reduces_tax_base() -> None:
    without = calculate_cost(material_cost=100_000, delivery_fee=0)
    with_delivery = calculate_cost(material_cost=100_000, delivery_fee=6_500)
    assert with_delivery.tax_base == pytest.approx(without.tax_base - 6_500, abs=0.01)
    assert with_delivery.final_cash == pytest.approx(without.final_cash, abs=0.01)


def test_delivery_income_is_not_excluded_from_tax_base() -> None:
    """FIN-10: клиентская доставка — доход, а не «мимо налоговой базы»."""
    without = calculate_cost(material_cost=100_000, delivery_fee_client=0)
    with_delivery = calculate_cost(material_cost=100_000, delivery_fee_client=10_000)
    assert with_delivery.tax_base == pytest.approx(without.tax_base + 10_000, abs=0.01)


def test_order_respects_policy_risk_and_min_margin() -> None:
    """CORE-05: OrderTotals передаёт risk_reserve/min_margin, а не только 30 %."""
    policy = PricingPolicy(risk_reserve_rate=0.05, min_margin_rate=0.15)
    order = calculate_order([product_from_result(_result(policy=policy))], policy=policy)
    assert order.aggregate.risk_reserve == pytest.approx(
        round(order.aggregate.cost_price * 0.05), abs=0.01
    )


def test_bonus_does_not_disable_final_total_check() -> None:
    """FIN-02: бонус дизайнера не отключает проверку сходимости итога."""
    discount = DiscountInfo(
        designer_bonus_enabled=True,
        designer_bonus_rate=0.10,
    )
    quote = quote_from_result(_result(discount=discount))
    quote["totals"]["furniture_cash"] = float(
        quote["totals"].get("furniture_cash") or 0
    ) + 1_000

    estimate = build_estimate(quote, quote_id="bonus-check")
    assert any(issue.code == "final_total_mismatch" for issue in estimate.issues)
