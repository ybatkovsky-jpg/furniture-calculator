"""Испытания C и D: совместный заказ и комплексная меблировка."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.domain.parametric_templates import template_bom
from app.domain.parts import Part
from app.services.calc_engine import calculate_full_cost
from app.services.order_calc import OrderProduct, calculate_order, product_from_result
from app.services.price_book import load_price_book_sync

DB = ROOT / "data" / "furniture.db"
PB = load_price_book_sync(DB)
MATS = {
    "ldsp": {"id": 1, "name": "ЛДСП EGGER", "price": 6650, "price_unit": "лист"},
    "facades": {"price": 9700, "price_unit": "м²", "name": "МДФ эмаль"},
    "edge": [{"name": "Кромка 0.8", "thickness_mm": 0.8, "price": 41},
             {"name": "Кромка 0.4", "thickness_mm": 0.4, "price": 22}],
}
HW = {"hinges": {"price": 165, "brand": "BOYARD"}, "handles": {"price": 250},
      "drawers": {"price": 900, "system": "СТАРТ"}}


def parts_of(key: str, width: int | None = None, module_id: str = "m") -> list[Part]:
    data = template_bom(key, **({"width_mm": width} if width else {}))
    parts = []
    for index, d in enumerate(data.get("details") or []):
        if d.get("material") == "ХДФ":
            continue
        parts.append(Part(
            id=f"{module_id}-p{index}", module_id=module_id, name=d["name"],
            material=d["material"], width_mm=int(d["width_mm"]), height_mm=int(d["height_mm"]),
            thickness_mm=float(d["thickness_mm"]), quantity=int(d.get("quantity") or 1),
            grain_direction=d.get("grain_direction"),
        ))
    return parts


def cost_of(key: str, width: int | None = None):
    data = template_bom(key, **({"width_mm": width} if width else {}))
    return calculate_full_cost(
        [data["module"]], MATS, HW, [], zone_type="Кухня", price_book=PB,
    )


print("=" * 72)
print("ИСПЫТАНИЕ C. Одна, две и три одинаковые тумбы 600")
print("=" * 72)
base = cost_of("lower_door", 600)
print(f"одна тумба: cost_price={base.cost_breakdown.cost_price} "
      f"material={base.cost_breakdown.material_cost} final={base.cost_breakdown.final_cash} "
      f"can_issue={base.can_issue_kp}")
for n in (1, 2, 3):
    products = []
    for i in range(n):
        products.append(OrderProduct(
            id=f"P{i+1}", name=f"Тумба {i+1}", material_cost=base.cost_breakdown.material_cost,
            edge_cost=base.cost_breakdown.edge_cost, facade_cost=base.cost_breakdown.facade_cost,
            hardware_cost=base.cost_breakdown.hardware_cost,
            glass_cost=base.cost_breakdown.glass_cost,
            countertop_cost=base.cost_breakdown.countertop_cost,
            accessories_cost=base.cost_breakdown.accessories_cost,
            fastener_cost=base.cost_breakdown.fastener_cost,
            parts=parts_of("lower_door", 600, f"m{i}"),
        ))
    order = calculate_order(products, sheet_sizes={"ЛДСП": (2750, 1830)})
    sheets = sum(g.sheets for g in order.joint_nesting)
    used = sum(g.used_area_m2 for g in order.joint_nesting)
    print(f"n={n}: material_sum={order.aggregate.material_cost:.2f} "
          f"(x{n} ровно: {order.aggregate.material_cost == round(base.cost_breakdown.material_cost*n, 2)}) "
          f"joint_sheets={sheets} used={used:.3f} м² "
          f"waste={[round(g.waste_percent,1) for g in order.joint_nesting]} "
          f"remnant={[g.remnant_area_m2 for g in order.joint_nesting]} "
          f"final={order.final_cash} замер={order.measurement} доставка={order.delivery}")

print()
print("=" * 72)
print("ИСПЫТАНИЕ D. Кухня + шкаф + тумба + стол в одном заказе")
print("=" * 72)
items = [("lower_door", 600, "Кухня"), ("wardrobe_hinged", 1200, "Спальня"),
         ("chest_drawers", 800, "Прихожая"), ("open_shelf", None, "Кухня")]
products = []
for i, (key, width, room) in enumerate(items):
    r = cost_of(key, width)
    products.append(OrderProduct(
        id=f"P{i+1}", name=f"{key}", room=room,
        material_cost=r.cost_breakdown.material_cost, edge_cost=r.cost_breakdown.edge_cost,
        facade_cost=r.cost_breakdown.facade_cost, hardware_cost=r.cost_breakdown.hardware_cost,
        glass_cost=r.cost_breakdown.glass_cost, countertop_cost=r.cost_breakdown.countertop_cost,
        accessories_cost=r.cost_breakdown.accessories_cost,
        fastener_cost=r.cost_breakdown.fastener_cost,
        parts=parts_of(key, width, f"m{i}"),
    ))
    print(f"  {key:16s} {room:10s} cost={r.cost_breakdown.cost_price:9.2f} "
          f"final={r.cost_breakdown.final_cash:10.2f} can_issue={r.can_issue_kp}")
order = calculate_order(products, sheet_sizes={"ЛДСП": (2750, 1830)})
print(f"заказ: изделий={len(order.products)} cost_price={order.aggregate.cost_price:.2f} "
      f"final={order.final_cash} замер={order.measurement} доставка={order.delivery} "
      f"рейсов={order.trips}")
print(f"общие строки: {order.shared}")
print(f"совместный раскрой: {[(g.material, g.thickness_mm, g.parts, g.sheets, round(g.used_area_m2,3)) for g in order.joint_nesting]}")
print(f"сумма материалов по изделиям не изменилась от совместного раскроя: "
      f"{order.aggregate.material_cost:.2f}")
