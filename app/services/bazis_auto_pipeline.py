"""Универсальный конвейер: подтверждённые модули → библиотека → БАЗИС.

Подбор выполняется по каталогу конструктивных типов. Точное совпадение
размеров — единственный автоматически собираемый вариант: произвольная
перестройка B3D без технолога не выполняется. Если точной конструкции
нет, заказ блокируется, а менеджер получает варианты и причины.
"""

from __future__ import annotations

from typing import Any

from app.services.bazis_type_catalog import (
    DIMENSION_KEYS,
    build_type_catalog,
    find_candidates,
)
from app.services.bazis_working_library import combined_library_spec


def _number(module: dict[str, Any], key: str) -> float:
    raw = module.get(key)
    if raw is None:
        raw = module.get(f"{key}_mm")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"модуль {module.get('id')}: отсутствует размер {key}"
        ) from exc
    if value <= 0:
        raise ValueError(
            f"модуль {module.get('id')}: размер {key} должен быть > 0"
        )
    return value


def _value(module: Any, key: str, default: Any = None) -> Any:
    if isinstance(module, dict):
        return module.get(key, default)
    return getattr(module, key, default)


def _recognition_type(module: Any) -> str:
    source_type = str(_value(module, "type", "") or "")
    facades = _value(module, "facades") or {}
    glass = bool(_value(module, "has_glass", False))
    if isinstance(facades, dict) and facades.get("type") == "glass":
        glass = True
    if source_type in {"upper_base", "upper"}:
        return "upper_glass" if glass else "upper"
    if source_type in {"penal", "tall"}:
        return "tall_fridge"
    if source_type in {"drawer_base", "drawer_unit", "lower_drawer"}:
        return "lower_drawers"
    if source_type == "lower_base":
        drawers = _value(module, "drawers") or {}
        count = int(drawers.get("count") or 0) if isinstance(drawers, dict) else 0
        facades_count = int(
            facades.get("count") or 0
        ) if isinstance(facades, dict) else 0
        if count and facades_count == 0:
            return "lower_drawers"
    return source_type


def order_from_confirmed_recognition(
    project_id: str,
    modules: list[Any],
    *,
    confirmed: bool,
    tier: str = "base",
    source: str = "confirmed_recognition",
) -> dict[str, Any]:
    """Преобразовать подтверждённые модули распознавания во вход заказа.

    Неподтверждённое распознавание не допускается к автоматической
    сборке. Типы распознавания переводятся в типы универсального каталога.
    """
    if not confirmed:
        raise ValueError(
            "распознавание не подтверждено менеджером: автоматическая "
            "сборка запрещена"
        )
    if not modules:
        raise ValueError("нет подтверждённых модулей")
    rows = []
    for index, module in enumerate(modules, start=1):
        facades = _value(module, "facades") or {}
        drawers = _value(module, "drawers") or {}
        rows.append({
            "id": str(_value(module, "id") or f"M{index}"),
            "type": _recognition_type(module),
            "width": _number(module, "width"),
            "height": _number(module, "height"),
            "depth": _number(module, "depth"),
            "quantity": int(_value(module, "quantity", 1) or 1),
            "facades": facades,
            "drawers": drawers,
        })
    return {
        "order_id": project_id,
        "confirmed": True,
        "tier": tier,
        "source": source,
        "modules": rows,
    }


def _nearest_any_type(
    catalog: dict[str, Any], module: dict[str, Any], limit: int
) -> list[dict[str, Any]]:
    target = {
        "width_mm": _number(module, "width"),
        "height_mm": _number(module, "height"),
        "depth_mm": _number(module, "depth"),
    }
    options = []
    for construction in catalog.get("constructions") or []:
        dims = construction.get("dimensions_mm") or {}
        deltas = {}
        score = 0.0
        for key in DIMENSION_KEYS:
            actual = dims.get(key)
            if actual is None:
                deltas[key] = None
                continue
            delta = target[key] - float(actual)
            deltas[key] = round(delta, 2)
            score += abs(delta)
        options.append({
            "construction_id": construction.get("id"),
            "type": construction.get("type"),
            "dimensions_mm": dims,
            "deltas_mm": deltas,
            "score": round(score, 2),
            "status": "type_mismatch",
            "reasons": ["другой конструктивный тип"],
        })
    options.sort(
        key=lambda row: (row["score"], str(row["construction_id"]))
    )
    return options[: max(1, int(limit))]


def plan_order(
    order: dict[str, Any],
    *,
    catalog: dict[str, Any] | None = None,
    options_limit: int = 3,
    strict_features: bool = True,
) -> dict[str, Any]:
    """Подобрать конструкции для каждого подтверждённого модуля."""
    order_id = str(order.get("order_id") or "").strip()
    modules = order.get("modules") or []
    if not order_id:
        raise ValueError("не задан order_id")
    if not modules:
        raise ValueError("в заказе нет модулей")
    type_catalog = catalog or build_type_catalog()
    rows = []
    blocking = []
    for index, module in enumerate(modules, start=1):
        module_id = str(module.get("id") or f"M{index}")
        type_key = str(module.get("type") or "")
        candidates = find_candidates(
            type_catalog, module, limit=options_limit,
            strict_features=strict_features,
        )
        exact = [row for row in candidates if row["status"] == "exact"]
        adaptable = [
            row for row in candidates if row["status"] == "adaptable"
        ]
        selected = exact[0] if exact else None
        substitution = None
        blocked_substitution = False
        original_construction = (
            module.get("original_construction")
            or module.get("source_construction")
        )
        if (
            selected is not None
            and original_construction
            and str(original_construction) != str(
                selected.get("construction_id")
            )
        ):
            if not module.get("substitution_approved"):
                selected = None
                blocked_substitution = True
                status = "blocked_substitution_not_approved"
                message = (
                    f"модуль {module_id}: замена исходной конструкции "
                    f"{original_construction!r} на библиотечную "
                    f"{exact[0].get('construction_id')!r} не подтверждена"
                )
            else:
                substitution = {
                    "from": str(original_construction),
                    "to": str(selected.get("construction_id")),
                    "approved": True,
                    "reason": str(
                        module.get("substitution_reason") or ""
                    ),
                }
        if blocked_substitution:
            pass
        elif selected is not None:
            status = "selected_exact"
            message = None
        elif adaptable:
            status = "blocked_adaptation_required"
            message = (
                f"модуль {module_id}: нет точной конструкции; "
                "перестройка B3D требует технолога"
            )
        elif candidates:
            status = "blocked_no_allowed_adaptation"
            message = (
                f"модуль {module_id}: размеры вне разрешённых адаптаций"
            )
        else:
            status = "blocked_unknown_type"
            message = (
                f"модуль {module_id}: тип {type_key!r} отсутствует в библиотеке"
            )
        if message:
            blocking.append(message)
        options = candidates
        if not options:
            options = _nearest_any_type(
                type_catalog, module, options_limit
            )
        rows.append({
            "module_id": module_id,
            "type": type_key,
            "requested": {
                "width_mm": _number(module, "width"),
                "height_mm": _number(module, "height"),
                "depth_mm": _number(module, "depth"),
                "quantity": int(module.get("quantity") or 1),
            },
            "status": status,
            "selected": selected,
            "selected_construction_id": (
                selected["construction_id"] if selected else None
            ),
            "message": message,
            "options": options,
            "requested_features": (
                candidates[0].get("requested_features")
                if candidates else None
            ),
            "feature_mismatches": (
                selected.get("feature_mismatches")
                if selected else []
            ),
            "substitution": substitution,
        })
    ready = bool(rows) and all(row["selected"] for row in rows)
    return {
        "order_id": order_id,
        "tier": str(order.get("tier") or "base"),
        "project_name": order_id,
        "buildable": ready,
        "status": "ready_for_assembly" if ready else "blocked",
        "blocking": blocking,
        "modules": rows,
        "catalog_source": type_catalog.get("source"),
        "note": (
            "Собираются только точные библиотечные конструкции. "
            "Адаптация размеров вне опубликованной записи блокируется "
            "до решения технолога. Проверяются двери, ящики, полки, "
            "перегородки и стекло (strict_features)."
        ),
    }


def assembly_specs(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Позиции модулей в одну линию; деталировка от этого не зависит."""
    if not plan.get("buildable"):
        raise ValueError("план не готов к сборке")
    cursor = 0.0
    specs = []
    for row in plan["modules"]:
        selected = row["selected"]
        if selected is None:
            raise ValueError(f"модуль {row['module_id']} не выбран")
        requested = row["requested"]
        width = float(requested["width_mm"])
        specs.append({
            "id": row["module_id"],
            "construction_id": selected["construction_id"],
            "b3d_file": selected["b3d_file"],
            "x": cursor,
            "y": 0.0,
            "z": 0.0,
            "width_mm": width,
            "height_mm": float(requested["height_mm"]),
            "depth_mm": float(requested["depth_mm"]),
            "quantity": int(requested.get("quantity") or 1),
        })
        cursor += width
    return specs


def detailing_from_b3d_trees(
    plan: dict[str, Any],
    trees: dict[str, dict],
    *,
    price_catalog: dict[str, list[dict]],
    policy: Any,
    tier_key: str | None = None,
    matches: list[dict] | None = None,
) -> dict[str, Any]:
    """Смета только из деревьев, извлечённых из собранного B3D."""
    if not plan.get("buildable"):
        raise ValueError("нельзя считать заблокированный заказ")
    module_ids = [row["module_id"] for row in plan["modules"]]
    missing = [module_id for module_id in module_ids if module_id not in trees]
    if missing:
        raise ValueError(f"в B3D нет модулей: {', '.join(missing)}")
    construction_ids = {
        row["module_id"]: str(row["selected_construction_id"])
        for row in plan["modules"]
    }
    return combined_library_spec(
        {module_id: trees[module_id] for module_id in module_ids},
        price_catalog,
        policy,
        tier_key=tier_key or plan.get("tier") or "base",
        job_id=f"auto-order-{plan['order_id']}",
        matches=matches,
        project_name=plan["order_id"],
        project_number=f"{plan['order_id']}:AUTO",
        construction_ids=construction_ids,
    )


__all__ = [
    "assembly_specs",
    "detailing_from_b3d_trees",
    "order_from_confirmed_recognition",
    "plan_order",
]
