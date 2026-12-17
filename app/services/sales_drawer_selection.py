"""Индивидуальный подбор систем ящиков для sales-MVP.

Выбор идёт по каждому фасаду-ящику отдельно: высота фасада, ширина,
глубина корпуса, назначение, доводчик и совместимость комплекта поставщика.
Это не второй расчётный движок: результат — выбранные позиции каталога,
которые затем тарифицируются существующим cost_lines.
"""

from __future__ import annotations

import re
from math import isfinite
from typing import Any

from app.services.sales_rules import load_hardware_catalog

TIER_BRANDS = {
    "standard": ("СТАРТ", "BOYARD"),
    "premium": ("AVANTECH YOU", "INNOTECH", "TANDEMBOX"),
    "vip": ("LEGRABOX",),
}

SHALLOW_PURPOSES = {
    "cutlery", "utensils", "small_accessories",
}
HIGH_LOAD_PURPOSES = {
    "pots", "cookware", "large_utensils",
}
MEDIUM_LOAD_PURPOSES = {
    "dry_goods", "pantry_stock", "general_storage",
}

# Простые требования совместимости; производитель всё равно подтверждает
# итоговую комплектацию (в результатах остаётся флаг confirmation).
MIN_DEPTH_MM = {"default": 450.0}
FRONT_HEIGHT_CLEARANCE_MM = 3.0
MIN_FRONT_WIDTH_MM = 250.0
MAX_FRONT_WIDTH_MM = 1200.0
DRAWER_ROW_CATEGORY = "Ящики"
REQUIRED_LOAD_KG = {"shallow": 15.0, "medium": 25.0, "high": 40.0}


def _row_number(row: dict[str, Any], *keys: str) -> float | None:
    """Число из строки каталога или её блока compatibility."""
    sources = [row, row.get("compatibility") or {}]
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in keys:
            value = source.get(key)
            if value is None or isinstance(value, bool):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if isfinite(number) and number > 0:
                return number
    return None


def _height_from_name(name: str) -> float | None:
    match = re.search(r"(\d{2,3})\s*мм", name)
    if not match:
        match = re.search(r"h\s*=\s*(\d{2,3})", name, re.IGNORECASE)
    return float(match.group(1)) if match else None


def _soft_close_status(name: str, row: dict[str, Any]) -> str:
    """Вернуть confirmed/unconfirmed/unsupported по явному источнику."""
    low = name.casefold()
    brand = str(row.get("brand") or "").casefold()
    if any(token in low for token in (
        "push", "tip on", "tip-on", "без доводчика", "p20",
        "внутренний", "под духовку",
    )):
        return "unsupported"
    compatibility = row.get("compatibility") or {}
    if isinstance(compatibility, dict) and compatibility.get("soft_close") is True:
        return "confirmed"
    if "доводчик" in low or "blumotion" in low:
        return "confirmed"
    # Семейства, у которых доводчик является штатным для базовой серии
    # (подтверждено архивными заказами и разделами прайса «... С ДОВОДЧИКОМ»).
    if "boyard" in brand and "старт" in brand:
        return "confirmed"
    if ("tandembox" in low or "legrabox" in low) and "tip" not in low:
        return "confirmed"
    if ("avantech" in low or "innotech" in low) and "с доводчиком" in low:
        return "confirmed"
    # Отсутствие слов «без доводчика» НЕ подтверждает доводчик.
    return "unconfirmed"


def _catalog_candidates(catalog: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if catalog is None:
        catalog = load_hardware_catalog()
    result = []
    for row in catalog.get("rows") or []:
        if not isinstance(row, dict):
            continue
        if row.get("category") != DRAWER_ROW_CATEGORY:
            continue
        if not row.get("is_complete_kit"):
            continue
        if row.get("kit_scope") not in {None, "drawer_system"}:
            continue
        if not row.get("unit_price"):
            continue
        if row.get("unit") not in {"шт", "компл"}:
            continue
        name = str(row.get("name") or "")
        soft_close_status = _soft_close_status(name, row)
        if soft_close_status == "unsupported":
            continue
        height = _height_from_name(name)
        if height is None:
            continue
        result.append({
            **row,
            "_height_mm": height,
            "_tier_rank": _tier_rank(name),
            "_soft_close_status": soft_close_status,
            "_min_depth_mm": (
                _row_number(row, "min_depth_mm", "depth_mm")
                or MIN_DEPTH_MM["default"]
            ),
            "_min_width_mm": (
                _row_number(row, "min_width_mm") or MIN_FRONT_WIDTH_MM
            ),
            "_max_width_mm": (
                _row_number(row, "max_width_mm") or MAX_FRONT_WIDTH_MM
            ),
            "_max_load_kg": _row_number(row, "max_load_kg", "load_kg"),
        })
    return result


def _tier_rank(name: str) -> dict[str, int]:
    upper = name.upper()
    ranks = {}
    for tier, brands in TIER_BRANDS.items():
        rank = next(
            (index for index, brand in enumerate(brands) if brand in upper),
            len(brands) + 1,
        )
        ranks[tier] = rank
    return ranks


def _front_checks(
    module: dict[str, Any], front: dict[str, Any],
) -> tuple[float, float, float, str]:
    def dimension(value: Any) -> float:
        try:
            number = float(value) if not isinstance(value, bool) else 0.0
        except (TypeError, ValueError, OverflowError):
            return 0.0
        return number if isfinite(number) and number > 0 else 0.0

    width = dimension(front.get("width_mm"))
    height = dimension(front.get("height_mm"))
    depth = dimension(module.get("depth_mm") or module.get("depth"))
    purpose = str(
        front.get("purpose_proposal") or front.get("purpose")
        or "general_storage"
    )
    return width, height, depth, purpose


def select_drawer_systems(
    modules: list[dict[str, Any]],
    *,
    tier: str = "standard",
    catalog: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Подобрать систему для каждого front.kind == "drawer".

    Возвращает {front_id: selection}. Нет подходящей позиции — status
    "unresolved" с причинами, без молчаливой подмены.
    """
    if tier not in TIER_BRANDS:
        raise ValueError(f"неизвестный tier: {tier}")
    candidates = _catalog_candidates(catalog)
    result: dict[str, dict[str, Any]] = {}
    for module in modules:
        if not isinstance(module, dict):
            continue
        fronts = module.get("fronts") or module.get("sales_fronts") or []
        if not isinstance(fronts, list):
            continue
        mid = str(module.get("id") or "")
        for front in fronts:
            if not isinstance(front, dict) or front.get("kind") != "drawer":
                continue
            fid = str(front.get("id") or f"{mid}:drawer")
            width, height, depth, purpose = _front_checks(module, front)
            load_class = (
                "high" if purpose in HIGH_LOAD_PURPOSES
                else ("medium" if purpose in MEDIUM_LOAD_PURPOSES else "shallow")
            )
            required_load = REQUIRED_LOAD_KG[load_class]
            reasons: list[str] = []
            if width < MIN_FRONT_WIDTH_MM or width > MAX_FRONT_WIDTH_MM:
                reasons.append(
                    f"ширина фасада {width:g} мм вне диапазона "
                    f"{MIN_FRONT_WIDTH_MM:g}–{MAX_FRONT_WIDTH_MM:g} мм"
                )
            if height <= FRONT_HEIGHT_CLEARANCE_MM:
                reasons.append("высота фасада не подтверждена")
            if depth <= 0:
                reasons.append("глубина корпуса не подтверждена")
            compatible = []
            for row in candidates:
                # Политика комплектации: доводчик обязателен, неподтверждённые
                # позиции не подменяют его молча.
                if row["_soft_close_status"] != "confirmed":
                    continue
                row_height = float(row["_height_mm"])
                if row_height > height - FRONT_HEIGHT_CLEARANCE_MM:
                    continue
                if depth > 0 and depth < float(row["_min_depth_mm"]):
                    continue
                if (
                    width < float(row["_min_width_mm"])
                    or width > float(row["_max_width_mm"])
                ):
                    continue
                row_load = row.get("_max_load_kg")
                if row_load is not None and float(row_load) < required_load:
                    continue
                compatible.append(row)
            if not compatible and not reasons:
                min_catalog_depth = min(
                    (float(row["_min_depth_mm"]) for row in candidates),
                    default=MIN_DEPTH_MM["default"],
                )
                if depth > 0 and depth < min_catalog_depth:
                    reasons.append(
                        f"глубина корпуса {depth:g} мм меньше минимальной "
                        f"монтажной глубины каталога {min_catalog_depth:g} мм"
                    )
            if compatible and not reasons:
                preferred = [
                    row for row in compatible
                    if row["_tier_rank"][tier] <= 1
                ]
                pool = preferred or compatible
                shallow = purpose in SHALLOW_PURPOSES
                if purpose == "cutlery":
                    # Лоток для приборов — не в 86-мм короб: берём
                    # минимально достаточную высоту от 110 мм.
                    deep_enough = [
                        row for row in pool
                        if float(row["_height_mm"]) >= 110.0
                    ]
                    if deep_enough:
                        pool = deep_enough
                if shallow:
                    # Для приборов/мелочи — минимально достаточная высота;
                    # для глубоких — максимальная вместимость в допуске.
                    pool = sorted(pool, key=lambda row: (
                        row["_tier_rank"][tier],
                        row["_height_mm"],
                        float(row.get("unit_price") or 0),
                    ))
                else:
                    pool = sorted(pool, key=lambda row: (
                        row["_tier_rank"][tier],
                        -row["_height_mm"],
                        float(row.get("unit_price") or 0),
                    ))
                selected = pool[0]
                selection = {
                    "id": selected.get("id"),
                    "sku": selected.get("article") or "",
                    "name": selected.get("name"),
                    "brand": selected.get("brand"),
                    "price": float(selected.get("unit_price") or 0),
                    "unit": selected.get("unit") or "шт",
                    "height_mm": selected["_height_mm"],
                    "status": "selected",
                    "stage": "candidate_selected",
                    "compatibility_status": "unconfirmed",
                    "price_status": (
                        "confirmed" if float(selected.get("unit_price") or 0) > 0
                        else "unconfirmed"
                    ),
                    "stages": {
                        "proposed": True,
                        "candidate_selected": True,
                        "compatibility_confirmed": False,
                        "price_confirmed": float(selected.get("unit_price") or 0) > 0,
                    },
                    "purpose": purpose,
                    "checks": {
                        "front_width_mm": width,
                        "front_height_mm": height,
                        "module_depth_mm": depth,
                        "max_box_height_mm": height - FRONT_HEIGHT_CLEARANCE_MM,
                        "min_depth_mm": selected["_min_depth_mm"],
                        "soft_close": selected["_soft_close_status"] == "confirmed",
                        "soft_close_status": selected["_soft_close_status"],
                        "load_class": load_class,
                        "required_load_kg": required_load,
                        "max_load_kg": selected.get("_max_load_kg"),
                        "load_status": (
                            "confirmed"
                            if selected.get("_max_load_kg") is not None
                            and float(selected["_max_load_kg"]) >= required_load
                            else "unconfirmed"
                        ),
                        "compatible_candidates": len(compatible),
                    },
                    "manufacturer_confirmation_required": True,
                    "soft_close_status": selected["_soft_close_status"],
                    "reasons": reasons,
                }
            else:
                selection = {
                    "id": None, "sku": "", "name": None, "brand": None,
                    "price": 0.0, "unit": "шт", "height_mm": None,
                    "status": "unresolved", "purpose": purpose,
                    "stage": "proposed",
                    "compatibility_status": "unconfirmed",
                    "price_status": "unconfirmed",
                    "stages": {
                        "proposed": True,
                        "candidate_selected": False,
                        "compatibility_confirmed": False,
                        "price_confirmed": False,
                    },
                    "checks": {
                        "front_width_mm": width,
                        "front_height_mm": height,
                        "module_depth_mm": depth,
                        "max_box_height_mm": height - FRONT_HEIGHT_CLEARANCE_MM,
                        "min_depth_mm": None,
                        "soft_close": False,
                        "soft_close_status": "unconfirmed",
                        "load_class": load_class,
                        "required_load_kg": required_load,
                        "max_load_kg": None,
                        "load_status": "unconfirmed",
                        "compatible_candidates": 0,
                    },
                    "manufacturer_confirmation_required": True,
                    "soft_close_status": "unconfirmed",
                    "reasons": reasons + [
                        (
                            "нет совместимой системы ящика в каталоге "
                            "с требуемой высотой/шириной/доводчиком"
                        )
                    ],
                }
            result[fid] = selection
    return result


def apply_drawer_selections(
    modules: list[dict[str, Any]], selections: dict[str, dict[str, Any]],
) -> None:
    """Записать выбор в front["selected_drawer_system"] (in-place)."""
    for module in modules:
        if not isinstance(module, dict):
            continue
        for front in module.get("fronts") or module.get("sales_fronts") or []:
            if not isinstance(front, dict) or front.get("kind") != "drawer":
                continue
            fid = str(front.get("id") or "")
            selection = selections.get(fid)
            if selection:
                front["selected_drawer_system"] = selection


def compatibility_note(front_height_mm: float) -> list[str]:
    """Пояснение, почему 187/193-мм системы не подходят под фасад 176,2 мм."""
    limit = front_height_mm - FRONT_HEIGHT_CLEARANCE_MM
    return [
        f"фасад {front_height_mm:g} мм: допустимая высота короба ≤ {limit:g} мм",
        "системы 187 мм и 193 мм несовместимы: короб выше фасада",
    ]
