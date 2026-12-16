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
    compare_profile_lengths,
)


def overlay_source_hardware(
    source_elements: list[dict[str, Any]],
    products: list[dict[str, Any]],
    source_profiles: list[dict[str, Any]] | None = None,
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
        if category == "profile":
            continue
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
        if category == "profile":
            continue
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
    if source_profiles:
        profiles = compare_profile_lengths(source_profiles, updated)
        profile_missing = float(profiles["source_m"]) - float(profiles["b3d_m"])
        if profile_missing > 0.001:
            element = source_profiles[0]
            name = str(element.get("name") or "Профиль")
            target_lines.append({
                "name": f"{name} (PRO100)",
                "code": "PRO100-profile",
                "quantity": round(profile_missing, 4),
                "unit": "м",
                "price": None,
                "object_count": 0,
                "purchase_verified": False,
                "quantity_verified": True,
                "quantity_status": "source_pro100",
                "quantity_basis": "source_profile_length_minus_library_b3d",
                "source": "pro100_details",
            })
            added.append({
                "category": "profile",
                "name": name,
                "quantity": round(profile_missing, 4),
            })
    return {"products": updated, "added": added}


def reconcile_source_hardware(
    source_elements: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> dict[str, Any]:
    """Привести штучную фурнитуру B3D к количеству исходных elements.txt.

    Длина профилей в метрах не укорачивается: у PRO100 и B3D разные
    единицы, для них нужна отдельная проверка. Все изменения возвращаются
    в отчёте, цены не назначаются.
    """
    source_counts: dict[str, float] = defaultdict(float)
    source_by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for element in source_elements:
        category = _category(str(element.get("name") or ""))
        if not category:
            continue
        quantity = float(element.get("quantity") or 0)
        source_counts[category] += quantity
        source_by_category[category].append(element)

    updated = copy.deepcopy(products)
    removed: list[dict[str, Any]] = []
    reduced: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    if not updated:
        return {
            "products": updated,
            "removed": removed,
            "reduced": reduced,
            "added": added,
        }
    remaining = dict(source_counts)
    for product in updated:
        lines = product.get("extra_materials") or []
        kept = []
        for line in lines:
            if not isinstance(line, dict):
                kept.append(line)
                continue
            unit = str(line.get("unit") or "").lower()
            if unit in {"м", "m", "м.п."}:
                kept.append(line)
                continue
            category = _category(str(line.get("name") or ""))
            if category is None:
                kept.append(line)
                continue
            quantity = float(line.get("quantity") or 0)
            allowed = remaining.get(category, 0)
            if allowed <= 0:
                removed.append({
                    "category": category,
                    "name": line.get("name"),
                    "quantity": quantity,
                })
                continue
            if quantity > allowed:
                line = {**line, "quantity": allowed}
                reduced.append({
                    "category": category,
                    "name": line.get("name"),
                    "quantity": quantity - allowed,
                })
            remaining[category] = allowed - float(line.get("quantity") or 0)
            kept.append(line)
        product["extra_materials"] = kept

    first = updated[0]
    for category, count in remaining.items():
        if count <= 0:
            continue
        elements = source_by_category.get(category) or []
        if not elements:
            continue
        element = elements[0]
        name = str(element.get("name") or category)
        first.setdefault("extra_materials", []).append({
            "name": f"{name} (PRO100)",
            "code": f"PRO100-{category}",
            "quantity": count,
            "unit": "шт",
            "price": None,
            "object_count": 0,
            "purchase_verified": False,
            "quantity_verified": True,
            "quantity_status": "source_pro100",
            "quantity_basis": "source_elements_exact",
            "source": "pro100_elements",
        })
        added.append({
            "category": category,
            "name": name,
            "quantity": count,
        })
    return {
        "products": updated,
        "removed": removed,
        "reduced": reduced,
        "added": added,
    }


__all__ = [
    "overlay_source_hardware",
    "reconcile_source_hardware",
]
