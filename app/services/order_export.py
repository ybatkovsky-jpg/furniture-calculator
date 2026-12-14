"""Экспорт заказа в КП/Excel/Telegram/Web без пересчёта.

Единственный источник чисел — `OrderTotals` из order_calc.
Строки КП строятся из тех же компонентов, что и `CostBreakdown`, поэтому
их сумма равна `final_cash` (CORE-03).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook

from app.services.order_calc import OrderTotals

COMPONENT_FIELDS = (
    "material_cost",
    "edge_cost",
    "facade_cost",
    "hardware_cost",
    "glass_cost",
    "lighting_cost",
    "countertop_cost",
    "accessories_cost",
    "subcontractor_cost",
    "fastener_cost",
)


def product_total(product: Any) -> float:
    """Полная стоимость изделия по всем 10 компонентам (FIN-04)."""
    return round(
        sum(float(getattr(product, field, 0) or 0) for field in COMPONENT_FIELDS),
        2,
    )


def order_lines(order: OrderTotals) -> list[dict[str, Any]]:
    """Строки КП/Excel: сумма строк == final_cash, скидки и бонус видны."""
    b = order.aggregate
    rows: list[dict[str, Any]] = []
    for label, field in (
        ("ЛДСП/ХДФ", "material_cost"),
        ("Кромка", "edge_cost"),
        ("Фасады", "facade_cost"),
        ("Фурнитура", "hardware_cost"),
        ("Стекло", "glass_cost"),
        ("Подсветка", "lighting_cost"),
        ("Столешница", "countertop_cost"),
        ("Комплектующие", "accessories_cost"),
        ("Подрядчики", "subcontractor_cost"),
        ("Крепёж", "fastener_cost"),
    ):
        amount = round(float(getattr(b, field) or 0), 2)
        if amount:
            rows.append({"name": label, "amount": amount})
    rows.extend([
        {"name": "Изготовление", "amount": round(b.manufacturing, 2)},
        {"name": "Монтаж", "amount": round(b.installation, 2)},
        {"name": "Замер объекта", "amount": round(b.measurement, 2)},
        {"name": "Проектирование", "amount": round(b.design, 2)},
        {
            "name": "Прочие расходы",
            "amount": round(b.overhead + b.risk_reserve, 2),
        },
        {"name": "Прибыль", "amount": round(b.profit, 2)},
        {"name": "Технический директор", "amount": round(b.tech_director, 2)},
        {
            "name": "Зарплаты",
            "amount": round(b.manager_salary + b.designer_salary, 2),
        },
    ])
    if b.discount_amount > 0:
        rows.append({"name": "Скидка", "amount": -round(b.discount_amount, 2)})
    elif b.discount_amount < 0:
        rows.append({"name": "Наценка", "amount": -round(b.discount_amount, 2)})
    if b.designer_bonus_amount:
        rows.append(
            {"name": "Бонус дизайнера", "amount": round(b.designer_bonus_amount, 2)}
        )
    if b.delivery_client:
        rows.append({"name": "Доставка клиенту", "amount": round(b.delivery_client, 2)})
    total = round(sum(float(row["amount"]) for row in rows), 2)
    rows.append({"name": "ИТОГО", "amount": total})
    return rows


def order_is_balanced(order: OrderTotals, tolerance: float = 0.05) -> bool:
    """Сумма строк КП равна final_cash (CORE-03, этап 4)."""
    rows = order_lines(order)
    return abs(float(rows[-1]["amount"]) - float(order.final_cash)) <= tolerance


def kp_markdown(order: OrderTotals, title: str = "Коммерческое предложение") -> str:
    lines = [f"# {title}", "", "| Позиция | Сумма |", "|---|---:|"]
    for row in order_lines(order):
        lines.append(f"| {row['name']} | {float(row['amount']):,.2f} ₽ |")
    lines += ["", f"Наличными: **{order.final_cash:,.2f} ₽**",
              f"Безналом: **{order.final_noncash:,.2f} ₽**", "",
              "Предварительный расчёт; финальное КП — после проверки спецификации."]
    return "\n".join(lines)


def kp_dict(order: OrderTotals) -> dict[str, Any]:
    return {"lines": order_lines(order), "final_cash": order.final_cash,
            "final_noncash": order.final_noncash, "products": [
                {"id": p.id, "name": p.name, "room": p.room,
                 "total": product_total(p)} for p in order.products
            ]}


def telegram_text(order: OrderTotals) -> str:
    parts = [f"Заказ: {len(order.products)} изделий"]
    for product in order.products:
        parts.append(f"• {product.name} ({product.room})")
    parts.append(f"Наличными: {order.final_cash:,.0f} ₽")
    parts.append(f"Безналом: {order.final_noncash:,.0f} ₽")
    return "\n".join(parts)


def write_excel(order: OrderTotals, target: str | Path) -> Path:
    path = Path(target)
    wb = Workbook()
    ws = wb.active
    ws.title = "Заказ"
    ws.append(["Изделие", "Помещение", "Стоимость изделия"])
    for product in order.products:
        ws.append([product.name, product.room, product_total(product)])
    ws.append([])
    for row in order_lines(order):
        ws.append([row["name"], "", row["amount"]])
    ws.append([])
    ws.append(["Наличными", "", order.final_cash])
    ws.append(["Безналом", "", order.final_noncash])
    wb.save(path)
    return path


def web_payload(order: OrderTotals) -> dict[str, Any]:
    payload = order.as_dict()
    payload["kp"] = kp_dict(order)
    return payload
