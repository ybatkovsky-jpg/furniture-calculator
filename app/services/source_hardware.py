"""Сверка фурнитуры исходного PRO100 с фурнитурой собранного B3D.

Сопоставление идёт по назначению (петли, ручки, ножки, подвесы,
направляющие и т.п.), а не по точному названию поставщика. Это
диагностическая проверка полноты: она не заменяет закупочный прайс и
не подменяет количество исходных элементов.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any


_ROW = str.maketrans("", "", " \t\r\n")


def _category(name: str) -> str | None:
    text = name.translate(_ROW).lower()
    if any(word in text for word in (
        "направляющ", "tandem", "тандем", "quadro", "legrabox",
    )):
        return "drawer_slide"
    if any(word in text for word in (
        "подъемный", "подъёмный", "aventos", "механизм подъема",
    )):
        return "lift"
    if "петл" in text:
        return "hinge"
    if "ручк" in text:
        return "handle"
    if "ножк" in text or "опора" in text or "опоры" in text:
        return "leg"
    if any(word in text for word in (
        "подвес", "навес", "hanger",
    )):
        return "hanger"
    if any(word in text for word in (
        "саморез", "шуруп", "евровинт", "гвозд", "винт",
    )):
        return "fastener"
    if any(word in text for word in (
        "фиксатор", "клипс", "демпфер", "уголок", "полкодержател",
    )):
        return "fitting"
    if any(word in text for word in (
        "профиль", "gola", "гола",
    )):
        return "profile"
    return None


def _add(bucket: dict[str, float], name: str, quantity: float) -> None:
    key = _category(name)
    if key:
        bucket[key] += float(quantity)


def _from_extra_materials(products: list[dict[str, Any]]) -> dict[str, float]:
    bucket: dict[str, float] = defaultdict(float)
    for product in products:
        for line in product.get("extra_materials") or []:
            if not isinstance(line, dict):
                continue
            unit = str(line.get("unit") or "").lower()
            if unit in {"м", "m", "м.п."}:
                continue
            _add(bucket, str(line.get("name") or ""), line.get("quantity") or 0)
    return dict(bucket)


def compare_hardware(
    source_elements: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> dict[str, Any]:
    source: dict[str, float] = defaultdict(float)
    unmapped_source = []
    for element in source_elements:
        name = str(element.get("name") or "")
        if _category(name):
            _add(source, name, element.get("quantity") or 0)
        else:
            unmapped_source.append({
                "name": name,
                "quantity": element.get("quantity"),
            })
    calculated = _from_extra_materials(products)
    categories = {}
    missing = []
    shortfalls = []
    for category in sorted(set(source) | set(calculated)):
        source_count = source.get(category, 0)
        calculated_count = calculated.get(category, 0)
        categories[category] = {
            "source": source_count,
            "b3d": calculated_count,
        }
        if source_count > 0 and calculated_count == 0:
            missing.append(category)
        elif source_count > calculated_count:
            shortfalls.append({
                "category": category,
                "missing": source_count - calculated_count,
            })
    return {
        "categories": categories,
        "missing_categories": missing,
        "shortfalls": shortfalls,
        "unmapped_source": unmapped_source,
        "note": (
            "Сверка по назначению фурнитуры; точные бренды и цены "
            "проверяются в закупочной спецификации."
        ),
    }


def compare_profile_lengths(
    source_profiles: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> dict[str, Any]:
    source_m = sum(
        float(row.get("length_mm") or 0) * float(row.get("quantity") or 0)
        for row in source_profiles
    ) / 1000
    b3d_m = 0.0
    for product in products:
        for line in product.get("extra_materials") or []:
            if not isinstance(line, dict):
                continue
            name = str(line.get("name") or "").casefold()
            if "профиль" not in name and "gola" not in name:
                continue
            if "стеклодержатель" in name or "108" in name:
                continue
            if str(line.get("unit") or "").lower() in {"м", "m", "м.п."}:
                b3d_m += float(line.get("quantity") or 0)
    return {
        "source_m": round(source_m, 4),
        "b3d_m": round(b3d_m, 4),
        "delta_m": round(b3d_m - source_m, 4),
        "source_rows": source_profiles,
        "note": (
            "Исходные профили — штуки с длиной из PRO100; B3D — длина "
            "профильных линий в метрах. Разные бренды/назначения требуют "
            "проверки технологом."
        ),
    }


__all__ = ["compare_hardware", "compare_profile_lengths"]
