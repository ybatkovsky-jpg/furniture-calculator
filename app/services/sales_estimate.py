"""Адаптер продажного filling к существующему расчётному ядру.

Новый путь не считает цену самостоятельно: он переводит внешние модули в
схему RecognizedModule и вызывает calc_engine.calculate_full_cost.
"""

from __future__ import annotations

from typing import Any

from app.services.calc_engine import CalculationResult, calculate_full_cost
from app.services.sales_filling import propose_kitchen_filling

ENGINE_TYPES = {
    "lower_base": "lower_base",
    "drawer_base": "lower_base",
    "upper_base": "upper_base",
    "upper_glass": "upper_base",
    "penal": "penal",
    "lower_sink": "lower_base",
    "lower_oven": "lower_base",
    "tall_fridge": "penal",
    "open": "upper_base",
    "corner": "corner",
    "unknown": "lower_base",
}


def to_engine_modules(modules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Перевести modules из sales_filling в схему calc_engine."""
    result = []
    for module in modules:
        fronts = list(module.get("fronts") or [])
        hinged = sum(1 for f in fronts if f.get("kind") == "hinged")
        lift = sum(1 for f in fronts if f.get("kind") == "lift")
        drawers = sum(1 for f in fronts if f.get("kind") == "drawer")
        proposal = module.get("filling_proposal") or {}
        shelves = proposal.get("shelves")
        result.append({
            "type": ENGINE_TYPES.get(
                str(module.get("kind")), "lower_base"
            ),
            "width": module.get("width_mm") or 0,
            "depth": module.get("depth_mm") or 0,
            "height": module.get("height_mm") or 0,
            "quantity": 1,
            "facades": {"count": hinged + lift} if hinged + lift else {"count": 0},
            "drawers": {"count": drawers} if drawers else {"count": 0},
            "shelves": 0 if shelves is None else int(shelves),
            "has_glass": bool(module.get("kind") == "upper_glass"),
        })
    return result


def default_sales_selection() -> tuple[dict, dict, dict]:
    """Действующий прайс без изменения БД; петля с доводчиком из rules."""
    from app.services.sales_rules import load_sales_rules
    from app.web.server import (
        DB_PATH,
        default_materials,
        load_price_book_sync,
    )

    materials, hardware = default_materials()
    rules = load_sales_rules()
    hinge = rules.get("hinge_policy") or {}
    if hinge.get("system_id") and hinge.get("system_price"):
        hardware["hinges"] = {
            "id": int(hinge["system_id"]),
            "name": hinge.get("system_name"),
            "price": float(hinge["system_price"]),
        }
    return materials, hardware, load_price_book_sync(DB_PATH)


def estimate_sales_kitchen(
    modules: list[dict[str, Any]],
    *,
    selected_materials: dict | None = None,
    selected_hardware: dict | None = None,
    price_book: dict | None = None,
    zone_type: str = "Кухня",
    filling: dict | None = None,
) -> CalculationResult:
    if filling is None:
        filling = propose_kitchen_filling(modules)
    if selected_materials is None or selected_hardware is None or price_book is None:
        default_materials, default_hardware, default_price_book = (
            default_sales_selection()
        )
        selected_materials = selected_materials or default_materials
        selected_hardware = selected_hardware or default_hardware
        price_book = price_book or default_price_book
    return calculate_full_cost(
        to_engine_modules(filling["modules"]),
        selected_materials,
        selected_hardware,
        [],
        zone_type=zone_type,
        price_book=price_book,
    )


__all__ = [
    "default_sales_selection",
    "estimate_sales_kitchen",
    "to_engine_modules",
]
