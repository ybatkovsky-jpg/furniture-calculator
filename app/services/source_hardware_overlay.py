"""Дополнить спецификацию B3D фурнитурой, которой нет в библиотечной сборке.

Исходные элементы PRO100 добавляются только как недостающие позиции
(по назначению и количеству). Это не удаляет лишние библиотечные позиции
и не подменяет цену: неподтверждённые строки остаются без цены и должны
попасть в запрос поставщику.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from typing import Any

from app.services.source_hardware import (
    _category,
    compare_hardware,
)


def overlay_source_hardware(
    source_elements: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> dict[str, Any]:
    comparison = compare_hardware(source_elements, products)
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for element in source_elements:
        category = _category(str(element.get("name") or ""))
        if category:
            by_category[category].append(element)

    updated = copy.deepcopy(products)
    added: list[dict[str, Any]] = []
    if not updated:
        return {"products": updated, "added": added}
    target = updated[0]
    target_lines = target.setdefault("extra_materials", [])

    for shortfall in comparison["shortfalls"]:
        category = shortfall["category"]
        if category in comparison["missing_categories"]:
            continue
        missing = float(shortfall["missing"])
        source_elements_in_category = by_category.get(category) or []
        if not source_elements_in_category:
            continue
        element = source_elements_in_category[0]
        name = str(element.get("name") or category)
        target_lines.append({
            "name": f"{name} (PRO100)",
            "code": f"PRO100-{category}",
            "quantity": missing,
            "unit": "шт",
            "price": None,
            "object_count": 0,
            "purchase_verified": False,
            "quantity_verified": True,
            "quantity_status": "source_pro100",
            "quantity_basis": "source_elements_minus_library_b3d",
            "source": "pro100_elements",
        })
        added.append({
            "category": category,
            "name": name,
            "quantity": missing,
        })
    for category in comparison["missing_categories"]:
        for element in by_category.get(category) or []:
            name = str(element.get("name") or category)
            quantity = float(element.get("quantity") or 0)
            if quantity <= 0:
                continue
            target_lines.append({
                "name": f"{name} (PRO100)",
                "code": f"PRO100-{category}",
                "quantity": quantity,
                "unit": "шт",
                "price": None,
                "object_count": 0,
                "purchase_verified": False,
                "quantity_verified": True,
                "quantity_status": "source_pro100",
                "quantity_basis": "source_elements_missing_in_library_b3d",
                "source": "pro100_elements",
            })
            added.append({
                "category": category,
                "name": name,
                "quantity": quantity,
            })
    return {"products": updated, "added": added}


__all__ = ["overlay_source_hardware"]
