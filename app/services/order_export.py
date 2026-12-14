"""Экспорт заказа в КП/Excel/Telegram/Web без пересчёта.

Единственный источник чисел — `OrderTotals` из order_calc.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook

from app.services.order_calc import OrderTotals


def order_lines(order: OrderTotals) -> list[dict[str, Any]]:
    """Строки КП; сумма строк = final_cash, общие расходы один раз."""
    rows = [{"name": "Изделия (работа и материалы)", "amount": order.aggregate.total_base_cash}]
    rows.extend(order.shared)
    total = round(sum(float(row["amount"]) for row in rows), 2)
    rows.append({"name": "ИТОГО", "amount": total})
    return rows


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
                {"id": p.id, "name": p.name, "room": p.room} for p in order.products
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
        ws.append([product.name, product.room, product.material_cost + product.edge_cost
                   + product.facade_cost + product.hardware_cost])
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
