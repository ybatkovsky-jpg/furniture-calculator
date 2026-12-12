"""Проблемные позиции каталога: проверки единиц и обязательных полей."""

from __future__ import annotations

from typing import Any

SHEET_CATEGORIES = {"ЛДСП", "ХДФ", "МДФ", "МДФ плиты"}
PIECE_CATEGORIES = {"Петли", "Направляющие", "Ящики", "Ручки", "Подъёмники"}
EDGE_CATEGORIES = {"Кромка"}
COUNTERTOP = {"Столешницы"}
LIGHTING = {"Подсветка"}

ALLOWED_UNITS = {
    "ЛДСП": {"лист", "м²"},
    "ХДФ": {"лист", "м²"},
    "МДФ": {"лист", "м²"},
    "МДФ плиты": {"лист", "м²"},
    "Кромка": {"м", "рулон", "м²"},
    "Петли": {"шт", "пара", "комплект"},
    "Направляющие": {"шт", "комплект", "пара"},
    "Ящики": {"шт", "комплект"},
    "Столешницы": {"м", "м²", "шт"},
    "Подсветка": {"м", "шт", "комплект", "бухта"},
    "Фасады": {"м²", "шт"},
    "Стекло": {"м²", "шт"},
}


def audit_item(item: dict[str, Any]) -> list[str]:
    """Коды проблем одной позиции. Пустой список — явных проблем нет."""
    issues: list[str] = []
    category = (item.get("category") or "").strip()
    unit = (item.get("price_unit") or "").strip().lower()
    if not (item.get("sku") or item.get("manufacturer_sku") or item.get("supplier_sku")):
        issues.append("missing_sku")
    if not item.get("internal_id"):
        issues.append("missing_internal_id")
    if not (item.get("brand") or item.get("manufacturer") or "").strip():
        issues.append("missing_brand")
    allowed = ALLOWED_UNITS.get(category)
    if allowed and unit not in allowed:
        issues.append("unit_not_allowed")
    if (
        category in SHEET_CATEGORIES
        and unit == "лист"
        and (not item.get("sheet_width_mm") or not item.get("sheet_height_mm"))
    ):
        issues.append("missing_sheet_size")
    if category in EDGE_CATEGORIES:
        if item.get("thickness_mm") is None:
            issues.append("missing_edge_thickness")
        if unit == "рулон" and not item.get("pack_size"):
            issues.append("missing_roll_pack")
    if category in PIECE_CATEGORIES and unit in {"м", "м²"}:
        issues.append("piece_sold_by_length")
    if category in COUNTERTOP and unit == "м" and not (
        item.get("pack_size") or item.get("length_mm")
    ):
        issues.append("countertop_length_unknown")
    if category in LIGHTING and unit == "м" and not item.get("pack_size"):
        issues.append("led_pack_length_unknown")
    price = item.get("unit_price")
    if price is None:
        issues.append("missing_price")
    elif float(price) <= 0:
        issues.append("nonpositive_price")
    elif category in SHEET_CATEGORIES and float(price) < 500:
        issues.append("sheet_price_suspicious")
    elif category in EDGE_CATEGORIES and float(price) < 1:
        issues.append("edge_price_suspicious")
    return issues


def problem_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for item in items:
        issues = audit_item(item)
        if issues:
            result.append({**item, "issues": issues})
    return result
