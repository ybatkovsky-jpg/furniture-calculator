"""Независимый контрольный расчёт финансовых формул (без доверия к коду)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.cost_calc import DiscountInfo, calculate_cost
from app.services.order_calc import OrderProduct, calculate_order, product_from_result
from app.services.pricing_policy import PricingPolicy

MAT, EDGE, FAC, HW, GLASS = 50_000.0, 10_000.0, 30_000.0, 8_000.0, 2_000.0
COST = MAT + EDGE + FAC + HW + GLASS

pol = PricingPolicy()  # версия 1.0 / 30 % / 15 % / ×1.10
b = calculate_cost(
    material_cost=MAT, edge_cost=EDGE, facade_cost=FAC, hardware_cost=HW, glass_cost=GLASS,
    manufacturing_rate=pol.manufacturing_rate, installation_rate=pol.installation_rate,
    design_rate=pol.design_rate, overhead_rate=pol.overhead_rate,
    profit_rate=pol.profit_rate, tech_director_rate=pol.tech_director_rate,
    noncash_markup=pol.noncash_markup, measurement_fee=2500, delivery_fee=6500,
    delivery_fee_client=10000, min_margin_rate=0.15,
)

# ---- Независимый расчёт по формулам политики ----
manufacturing = round(COST * 0.80)
design = round(manufacturing * 0.10)
overhead = round(COST * 0.05)
base_no_install = COST + manufacturing + 2500 + design + overhead
markup = 1.30 * 1.015
share = 0.15 * markup
installation = round(base_no_install * share / (1 - share))
subtotal = COST + manufacturing + installation + 2500 + design + overhead
profit = round(subtotal * 0.30)
total_with_profit = subtotal + profit
tech = round(total_with_profit * 0.015)
base_cash = total_with_profit + tech
final_cash = base_cash + 10_000
final_noncash = round(base_cash * 1.10 + 10_000, 2)
install_share = installation / base_cash

print("КОНТРОЛЬНЫЙ ПРИМЕР: закупка =", COST)
print(f"code:   manufacturing={b.manufacturing} design={b.design} overhead={b.overhead} "
      f"install={b.installation} subtotal={b.subtotal} profit={b.profit} tech={b.tech_director} "
      f"base={b.total_base_cash} final={b.final_cash} noncash={b.final_noncash}")
print(f"manual: manufacturing={manufacturing} design={design} overhead={overhead} "
      f"install={installation} subtotal={subtotal} profit={profit} tech={tech} "
      f"base={base_cash} final={final_cash} noncash={final_noncash}")
print(f"delta: install={b.installation - installation} subtotal={b.subtotal - subtotal} "
      f"profit={b.profit - profit} final={round(b.final_cash - final_cash, 2)} "
      f"noncash={round(b.final_noncash - final_noncash, 2)}")
print(f"installation / furniture price = {install_share:.4%} (должно быть 15 %)")
print(f"tax: base={b.tax_base} usn={b.tax_usn} min={b.min_tax} accrual={b.tax_accrual} "
      f"net_profit={b.net_profit}")
print(f"tax check: revenue={b.final_cash} - expenses={COST + 6500} = {b.final_cash - COST - 6500}; "
      f"usn 15% = {round(max(0, b.final_cash - COST - 6500) * 0.15, 2)}; min 1% = {round(b.final_cash * 0.01, 2)}")

print()
print("=== Маржинальность vs наценка ===")
materials = b.cost_price
print(f"наценка на закупку: {(b.furniture_cash - materials) / materials:.1%}")
print(f"маржинальность от цены мебели: {(b.furniture_cash - b.subtotal) / b.furniture_cash:.1%}")
print(f"наценка на полную себестоимость: {(b.furniture_cash - b.subtotal) / b.subtotal:.1%}")
print(f"чистая прибыль (после УСН): {b.net_profit} / выручка {b.final_cash} = "
      f"{b.net_profit / b.final_cash:.1%}")

print()
print("=== Тот же заказ через OrderTotals (путь бота/веба) ===")
p = OrderProduct(id="P1", name="Изделие", material_cost=MAT, edge_cost=EDGE, facade_cost=FAC,
                 hardware_cost=HW, glass_cost=GLASS)
o = calculate_order([p], policy=pol)
print(f"order aggregate: cost={o.aggregate.cost_price} subtotal={o.aggregate.subtotal} "
      f"install={o.aggregate.installation} profit={o.aggregate.profit} "
      f"final={o.final_cash} noncash={o.final_noncash}")
print(f"DELTA vs calculate_full_cost: final={round(o.final_cash - b.final_cash, 2)} "
      f"noncash={round(o.final_noncash - b.final_noncash, 2)}")
print("Причина: calculate_order не передаёт risk_reserve_rate/min_margin_rate, "
      "а замер исключён из базы прибыли/монтажа (в calculate_cost — включён).")

print()
print("=== Скидка 10 % на тот же заказ ===")
d = DiscountInfo(discount_type="percent", discount_value=10)
b2 = calculate_cost(
    material_cost=MAT, edge_cost=EDGE, facade_cost=FAC, hardware_cost=HW, glass_cost=GLASS,
    manufacturing_rate=0.80, installation_rate=0.15, design_rate=0.10, overhead_rate=0.05,
    profit_rate=0.30, tech_director_rate=0.015, noncash_markup=1.10,
    measurement_fee=2500, delivery_fee=6500, delivery_fee_client=10000, discount=d,
)
print(f"base={b2.total_base_cash} discount={b2.discount_amount} "
      f"after_discount={b2.price_after_discount} final={b2.final_cash} "
      f"(= после скидки + 10 000: {round(b2.price_after_discount + 10000, 2)})")
print(f"скидка от базы: {b2.discount_amount / b2.total_base_cash:.2%}")
