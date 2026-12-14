"""Контрольные эксперименты аудита: order_calc / product_from_result / KP-строки."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.services.calc_engine import calculate_full_cost
from app.services.cost_calc import DiscountInfo
from app.services.order_calc import (
    OrderProduct,
    apply_order_totals,
    calculate_order,
    joint_nesting,
    product_from_result,
)
from app.services.order_export import kp_markdown, order_lines, write_excel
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
MATS = {
    "ldsp": {"id": 1, "name": "ЛДСП EGGER", "price": 5600},
    "facades": {"price": 6800},
    "edge": {"thickness": "0.8", "price": 50},
}
HW = {"hinges": {"price": 150}}

R = {}


def show(label, value):
    R[label] = value
    print(f"{label}: {value}")


def base_result(discount=None, policy=None):
    return calculate_full_cost(
        MODULES, MATS, HW, [], discount_info=discount,
        settings=policy, price_book={},
    )


print("=" * 70)
print("E1. Один модуль: исходный расчёт vs OrderTotals")
print("=" * 70)
res = base_result()
b = res.cost_breakdown
print(f"components: material={b.material_cost} edge={b.edge_cost} facade={b.facade_cost} "
      f"hardware={b.hardware_cost} glass={b.glass_cost} countertop={b.countertop_cost} "
      f"accessories={b.accessories_cost} fastener={b.fastener_cost}")
print(f"cost_price={b.cost_price} manufacturing={b.manufacturing} installation={b.installation} "
      f"measurement={b.measurement} design={b.design} overhead={b.overhead}")
print(f"subtotal={b.subtotal} profit={b.profit} total_base={b.total_base_cash} "
      f"final_cash={b.final_cash} final_noncash={b.final_noncash}")
print(f"bom modules={len(res.bom)} parts={sum(len(m.parts) for m in res.bom)} "
      f"parts_nesting_sheets={res.parts_nesting.sheets_count}")

p = product_from_result(res)
print(f"product_from_result: parts={len(p.parts)} material_cost={p.material_cost} "
      f"fastener={p.fastener_cost} accessories={p.accessories_cost}")
order = calculate_order([p])
print(f"order: measurement={order.measurement} delivery={order.delivery} "
      f"aggregate.cost_price={order.aggregate.cost_price} aggregate.subtotal={order.aggregate.subtotal} "
      f"aggregate.final_cash={order.aggregate.final_cash} final_cash={order.final_cash}")
print(f"joint_nesting groups={len(order.joint_nesting)}")
res2 = apply_order_totals(res, order)
b2 = res2.cost_breakdown
print(f"after apply_order_totals: cost_price={b2.cost_price} subtotal={b2.subtotal} "
      f"installation={b2.installation} profit={b2.profit} final_cash={b2.final_cash} "
      f"final_noncash={b2.final_noncash}")
print(f"DELTA final_cash (order - original): {round(b2.final_cash - b.final_cash, 2)}")

print()
print("=" * 70)
print("E2. 1/2/3 одинаковых изделия: совместный раскрой vs стоимость")
print("=" * 70)
for n in (1, 2, 3):
    parts = []
    for m in res.bom:
        parts.extend(m.parts)
    # каждый экземпляр изделия — свой набор деталей (копии с новыми id)
    all_parts = []
    for i in range(n):
        for part in parts:
            part2 = part.__class__(**{**part.__dict__, "id": f"{part.id}-{i}", "module_id": f"{part.module_id}-{i}"})
            all_parts.append(part2)
    products = [
        OrderProduct(id=f"P{i}", name=f"Тумба {i}", material_cost=b.material_cost,
                     edge_cost=b.edge_cost, facade_cost=b.facade_cost,
                     hardware_cost=b.hardware_cost, parts=all_parts[i::n])
        for i in range(n)
    ]
    o = calculate_order(products)
    sheets = sum(g.sheets for g in o.joint_nesting)
    used = sum(g.used_area_m2 for g in o.joint_nesting)
    print(f"n={n}: material_cost_sum={o.aggregate.material_cost:.2f} "
          f"joint_sheets={sheets} used_m2={used:.3f} "
          f"waste%={[round(g.waste_percent,1) for g in o.joint_nesting]} "
          f"technological_waste={[g.technological_waste_m2 for g in o.joint_nesting]} "
          f"remnant_m2={[g.remnant_area_m2 for g in o.joint_nesting]}")

print()
print("=" * 70)
print("E3. Скидка 10% + бонус дизайнера: сумма строк КП vs final_cash")
print("=" * 70)
disc = DiscountInfo(discount_type="percent", discount_value=10, designer_bonus_enabled=True,
                    designer_bonus_rate=0.10)
res3 = base_result(discount=disc)
b3 = res3.cost_breakdown
print(f"total_base={b3.total_base_cash} discount={b3.discount_amount} "
      f"price_after_discount={b3.price_after_discount} bonus={b3.designer_bonus_amount} "
      f"furniture_cash={b3.furniture_cash} final_cash={b3.final_cash}")
p3 = product_from_result(res3)
o3 = calculate_order([p3], discount=disc)
apply_order_totals(res3, o3)
rows = order_lines(o3)
total_rows = [r for r in rows if r["name"] == "ИТОГО"][0]["amount"]
print(f"KP rows total={total_rows} final_cash={o3.final_cash} "
      f"DELTA={round(total_rows - o3.final_cash, 2)}")
print(kp_markdown(o3))

print()
print("=" * 70)
print("E4. policy: 35% и risk_reserve 5% — доходят ли до OrderTotals?")
print("=" * 70)
pol35 = PricingPolicy(profit_rate=0.35, risk_reserve_rate=0.05, min_margin_rate=0.15)
r_a = base_result(policy=pol35)
ba = r_a.cost_breakdown
print(f"direct calculate_full_cost: profit_rate=0.35 risk=0.05 -> subtotal={ba.subtotal} "
      f"risk_reserve={ba.risk_reserve} profit={ba.profit} final={ba.final_cash}")
oa = calculate_order([product_from_result(r_a)], policy=pol35)
print(f"calculate_order(policy=35%): aggregate.risk_reserve={oa.aggregate.risk_reserve} "
      f"aggregate.subtotal={oa.aggregate.subtotal} aggregate.profit={oa.aggregate.profit} "
      f"final={oa.final_cash}")
oa_default = calculate_order([product_from_result(r_a)])
print(f"calculate_order(policy=None): aggregate.profit={oa_default.aggregate.profit} "
      f"final={oa_default.final_cash}")

print()
print("=" * 70)
print("E5. Excel заказа: сумма по изделиям vs компоненты")
print("=" * 70)
prod = OrderProduct(id="P1", name="Тумба", material_cost=1000, edge_cost=100, facade_cost=500,
                    hardware_cost=200, glass_cost=300, lighting_cost=50,
                    countertop_cost=400, accessories_cost=60, fastener_cost=70)
o5 = calculate_order([prod])
print(f"components sum={prod.material_cost + prod.edge_cost + prod.facade_cost + prod.hardware_cost + prod.glass_cost + prod.lighting_cost + prod.countertop_cost + prod.accessories_cost + prod.fastener_cost}")
print(f"excel per-product formula (material+edge+facade+hardware)="
      f"{prod.material_cost + prod.edge_cost + prod.facade_cost + prod.hardware_cost}")

print()
print("=" * 70)
print("E6. 7.3: детали не передаются -> joint_nesting пуст")
print("=" * 70)
print(f"parts in OrderProduct from result: {len(product_from_result(res).parts)}")
print(f"joint_nesting from real result: {joint_nesting([product_from_result(res)])}")

Path("_audit_work/2026-12-14/core_numbers.json").write_text(
    json.dumps(R, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
)
print("\nOK")
