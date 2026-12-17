"""Адаптер продажного filling к существующему расчётному ядру.

Новый путь не считает цену самостоятельно: он переводит внешние модули в
схему RecognizedModule и вызывает calc_engine.calculate_full_cost.
"""

from __future__ import annotations

from copy import deepcopy
from math import isfinite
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
    "tall_fridge": "tall_fridge",
    "open": "upper_base",
    "corner": "corner",
    "unknown": "lower_base",
}


def _front_area(front: dict) -> float | None:
    try:
        if isinstance(front.get("width_mm"), bool) or isinstance(front.get("height_mm"), bool):
            return None
        w, h = float(front["width_mm"]), float(front["height_mm"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not (isfinite(w) and isfinite(h) and w > 0 and h > 0):
        return None
    return w * h / 1_000_000


def sales_contract_issues(filling: dict) -> list[str]:
    """Explain gaps; a legacy diagnostic price is never a release approval."""
    issues = [
        f"Не подтверждено: {item.get('module') or item.get('front')}: {item.get('field')}"
        for item in filling.get("unresolved") or []
    ]
    for module in filling.get("modules") or []:
        mid = module.get("id")
        fronts = [
            f for f in module.get("fronts") or []
            if f.get("kind") in {"hinged", "lift", "drawer"}
        ]
        if any(f.get("kind") == "lift" for f in fronts):
            issues.append(f"{mid}: подъёмные фасады требуют отдельной спецификации механизма")
        if any(f.get("kind") == "drawer" for f in fronts):
            issues.append(f"{mid}: комплектность и размеры системы ящика требуют проверки")
        if any(f.get("purpose_proposal") == "cutlery" for f in fronts):
            issues.append(f"{mid}: органайзер требует конкретного артикула и строки закупки")
        if any(
            req.get("manufacturer_confirmation_required")
            for f in fronts for req in f.get("hardware_requirements") or []
        ):
            issues.append(f"{mid}: ограничения производителя петель не подтверждены")
        areas = [_front_area(f) for f in fronts]
        if any(area is None for area in areas):
            issues.append(f"{mid}: размеры фасадов неполны")
        elif fronts and module.get("kind") != "corner":
            envelope = _front_area(module)
            if envelope is not None and sum(areas) > envelope + 1e-9:
                issues.append(f"{mid}: суммарная площадь фасадов превышает площадь корпуса")
        if module.get("kind") in {"lower_sink", "lower_oven", "tall_fridge", "open", "unknown", "corner"}:
            issues.append(f"{mid}: специальная конструкция не проверена в сметном адаптере")
    return list(dict.fromkeys(issues))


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
            "id": module.get("id"),
            "sales_fronts": deepcopy(fronts),
            "sales_filling_proposal": deepcopy(proposal),
            "sales_explicit_shelves": shelves is not None,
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
            "shelf_kind": module.get("shelf_kind"),
            "door_system": module.get("door_system"),
            "handle_mode": module.get("handle_mode"),
            "metal_frame": bool(module.get("metal_frame", False)),
            "internal_drawers": int(module.get("internal_drawers") or 0),
            "has_glass": bool(
                module.get("kind") == "upper_glass"
                or any(f.get("material") == "glass" for f in fronts)
            ),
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
    price_book = load_price_book_sync(DB_PATH)
    # Стеклянные полки — подтверждённая ставка стекла из glass_calc; без неё
    # строка «Стеклянные полки» уходила в missing и блокировала КП.
    if "glass_shelf" not in price_book:
        from app.services.glass_calc import GLASS_PRICES

        price_book["glass_shelf"] = float(GLASS_PRICES["clear"])
    # Уголки цоколя есть в справочнике крепежа, но отдельной строки в прайсе
    # может не быть. Не оставляем их молчаливым нулём: подтверждённая
    # справочная цена 250 ₽/компл. (fastener_calc) используется как fallback.
    if "plinth_corner" not in price_book:
        from app.services.fastener_calc import FASTENER_PRICES

        price_book["plinth_corner"] = float(
            FASTENER_PRICES["plinth_corner"]
        )
    # Профиль витрины (хлыст 3 м) в текущем прайсе отдельной строкой не
    # заведён. Используем архивную подтверждённую цену 1 400 ₽/шт как
    # предварительный ориентир, пока поставщик не подтвердил актуальную.
    # Позиция всё равно показывается в смете отдельной строкой.
    if "aluminum_frame_profile" not in price_book:
        price_book["aluminum_frame_profile"] = 1400.0
    return materials, hardware, price_book


def estimate_sales_kitchen(
    modules: list[dict[str, Any]],
    *,
    selected_materials: dict | None = None,
    selected_hardware: dict | None = None,
    price_book: dict | None = None,
    zone_type: str = "Кухня",
    filling: dict | None = None,
    options: dict | None = None,
    settings: dict | None = None,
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
    result = calculate_full_cost(
        to_engine_modules(filling["modules"]),
        selected_materials,
        selected_hardware,
        [],
        zone_type=zone_type,
        price_book=price_book,
        options=options,
        settings=settings,
    )
    issues = sales_contract_issues(filling)
    # This MVP has no authenticated release workflow and does not yet price
    # every requirement. A diagnostic estimate must never authorize a KP.
    reason = "Sales MVP: предварительная смета, подтверждение КП недоступно"
    result.can_issue_kp = False
    result.blocking_reasons = list(dict.fromkeys(
        [*result.blocking_reasons, reason, *issues]
    ))
    result.warnings = list(dict.fromkeys([*result.warnings, reason, *issues]))
    result.completeness = {
        **result.completeness,
        "sales_status": "proposal_only",
        "sales_contract_issues": issues,
    }
    return result


__all__ = [
    "default_sales_selection",
    "estimate_sales_kitchen",
    "sales_contract_issues",
    "to_engine_modules",
]
