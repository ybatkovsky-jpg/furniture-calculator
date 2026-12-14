"""Контур B REAL-KITCHEN-02: проверенные библиотечные модули БАЗИС.

Собственный генератор кухни здесь не является расчётным путём. Модули
выбираются только из reviewed-манифеста библиотеки БАЗИС
(``scripts.bazis_module_selector``): точные измеренные габариты, явно
подтверждённая конструкция, уникальный артикул и совпавший SHA-256 файла.
Если подтверждения нет, контур B возвращает ``blocked`` с причиной.

Экспериментальный генератор ``build_real_kitchen_tree`` вызывается только
при явном ``allow_experimental_fallback=True`` и всегда помечается как
резервный, а не как проверенная конструкция.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.services.bazis_real_kitchen import MODULES, RealModule

ROOT = Path(__file__).resolve().parents[2]
CONTOUR = "B"
DEFAULT_INDEX = ROOT / "docs" / "bazis" / "B3D_INDEX.csv"


def _module_type(module: RealModule) -> str:
    if module.drawers:
        return "drawer_base"
    if module.kind.startswith("upper"):
        return "upper_base"
    if module.kind == "tall_fridge":
        return "tall"
    return "lower_base"


def _is_confirmed(module: RealModule) -> bool:
    evidence = module.evidence.casefold()
    return "подтверждено менеджером" in evidence or "tandem" in evidence


def confirmed_b_modules(
    modules: tuple[RealModule, ...] = MODULES,
) -> list[dict]:
    """Подтверждённые размеры для B; визуальные догадки сюда не входят."""
    result = []
    for module in modules:
        if not _is_confirmed(module):
            continue
        result.append({
            "id": module.key,
            "name": module.name,
            "type": _module_type(module),
            "width_mm": module.width_mm,
            "height_mm": module.height_mm,
            "depth_mm": module.depth_mm,
            "facades": module.doors,
            "drawers": module.drawers,
            "evidence": module.evidence,
            # Конструкция задаётся отдельным подтверждением технолога.
            "construction_id": None,
        })
    return result


def unconfirmed_b_modules(
    modules: tuple[RealModule, ...] = MODULES,
) -> list[dict]:
    return [
        {
            "id": module.key,
            "name": module.name,
            "width_mm": module.width_mm,
            "height_mm": module.height_mm,
            "depth_mm": module.depth_mm,
            "evidence": module.evidence,
            "reason": "размеры не подтверждены менеджером/технологом",
        }
        for module in modules if not _is_confirmed(module)
    ]


def _blocked(reasons: list[dict], *, selected: list[dict] | None = None,
             unconfirmed: list[dict] | None = None) -> dict:
    return {
        "contour": CONTOUR,
        "status": "blocked",
        "complete": False,
        "used_verified_library": bool(selected),
        "experimental_fallback": False,
        "selected_modules": selected or [],
        "blocked_reasons": reasons,
        "unconfirmed_modules": unconfirmed or unconfirmed_b_modules(),
        "client_price": {
            "available": False,
            "status": "blocked",
            "amount_cash": None,
            "amount_noncash": None,
            "blocking_reasons": [
                f"{reason.get('module_id')}: {reason.get('code')}"
                for reason in reasons
            ],
        },
        "note": (
            "Контур B использует только проверенные библиотечные конструкции "
            "БАЗИС; собственный генератор не вызывался."
        ),
    }


def estimate_contour_b(
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    modules: list[dict] | None = None,
    manifest: str | Path | None = None,
    index: str | Path | None = None,
    roots: dict[str, Path] | None = None,
    staging_dir: str | Path | None = None,
    tree_provider: Callable[[list[dict]], dict] | None = None,
    allow_experimental_fallback: bool = False,
    tier_key: str = "base",
    job_id: str = "real-kitchen-02-b",
) -> dict:
    """Выбрать проверенные библиотечные модули и посчитать спецификацию.

    ``tree_provider`` получает список выбранных модулей и обязан вернуть
    дерево, выгруженное из БАЗИС (или иной проверенный экспорт). Без него
    контур остаётся на шаге выбора библиотеки и не подменяется генератором.
    """
    from scripts.bazis_module_selector import SelectionError, select_module

    source_modules = (
        deepcopy(modules) if modules is not None else confirmed_b_modules()
    )
    unconfirmed = unconfirmed_b_modules()

    def fallback_if_allowed(blocked: dict) -> dict:
        if allow_experimental_fallback:
            blocked.update(_experimental_fallback(
                catalog, policy, unconfirmed=unconfirmed,
                reason="библиотечная конструкция не подтверждена",
                tier_key=tier_key, job_id=job_id,
            ))
        return blocked

    if not source_modules:
        return fallback_if_allowed(_blocked([{
            "module_id": None, "code": "no_confirmed_modules",
        }], unconfirmed=unconfirmed))
    if manifest is None or staging_dir is None or roots is None:
        return fallback_if_allowed(_blocked([{
            "module_id": None, "code": "reviewed_library_not_configured",
        }], unconfirmed=unconfirmed))
    selected: list[dict] = []
    reasons: list[dict] = []
    for index_, module in enumerate(source_modules):
        target = {
            "width": float(module["width_mm"]),
            "height": float(module["height_mm"]),
            "depth": float(module["depth_mm"]),
        }
        request = {
            "type": module.get("type"),
            "construction_id": module.get("construction_id"),
            "facades": module.get("facades"),
            "drawers": module.get("drawers"),
        }
        if module.get("bazis_module_id") is not None:
            request["bazis_module_id"] = module["bazis_module_id"]
        staging = Path(staging_dir) / f"module_{index_}.b3d"
        try:
            selected.append(select_module(
                request, target,
                index=Path(index) if index is not None else DEFAULT_INDEX,
                manifest=Path(manifest),
                roots={key: Path(value) for key, value in roots.items()},
                staging=staging,
            ))
        except SelectionError as exc:
            reasons.append({
                "module_id": module.get("id"),
                "code": exc.code,
                "target_mm": target,
                "candidates": exc.candidates,
            })
    if reasons:
        blocked = _blocked(reasons, selected=selected, unconfirmed=unconfirmed)
        return fallback_if_allowed(blocked)
    if tree_provider is None:
        return fallback_if_allowed(_blocked([{
            "module_id": None, "code": "library_tree_export_required",
            "note": "нужен экспорт дерева выбранных модулей из БАЗИС",
        }], selected=selected, unconfirmed=unconfirmed))
    tree = tree_provider(selected)
    from app.services.bazis_tier_estimate import tier_estimate
    from app.services.bazis_tree_import import tree_to_spec

    spec = tree_to_spec(tree)
    row = tier_estimate(
        spec,
        tier_key=tier_key,
        catalog=catalog,
        hardware_counts={},
        job_id=job_id,
        policy=policy,
    )
    row.update({
        "contour": CONTOUR,
        "status": "preliminary",
        "used_verified_library": True,
        "experimental_fallback": False,
        "selected_modules": selected,
        "unconfirmed_modules": unconfirmed,
        "client_price": {
            **row.get("client_price", {}),
            "available": False,
            "status": "blocked",
            "amount_cash": None,
            "amount_noncash": None,
            "blocking_reasons": list(dict.fromkeys(
                list((row.get("client_price") or {}).get(
                    "blocking_reasons") or [])
                + ["контур B: нужен технолог, библиотека диагностическая"]
            )),
        },
        "note": "Библиотечные конструкции БАЗИС; производственная приёмка не выполнена.",
    })
    return row


def _experimental_fallback(
    catalog: dict[str, list[dict]], policy: Any, *,
    unconfirmed: list[dict], reason: str, tier_key: str, job_id: str,
) -> dict:
    """Явно помеченный резервный расчёт собственным генератором."""
    from app.services.bazis_real_kitchen import estimate_real_kitchen

    row = estimate_real_kitchen(catalog, policy)
    row.update({
        "contour": CONTOUR,
        "status": "experimental_fallback",
        "used_verified_library": False,
        "experimental_fallback": True,
        "fallback_reason": reason,
        "unconfirmed_modules": unconfirmed,
        "client_price": {
            **(row.get("client_price") or {}),
            "available": False,
            "status": "blocked",
            "amount_cash": None,
            "amount_noncash": None,
        },
        "note": (
            "Экспериментальный резервный генератор; не является проверенной "
            "библиотечной конструкцией БАЗИС."
        ),
    })
    return row


__all__ = [
    "CONTOUR",
    "confirmed_b_modules",
    "estimate_contour_b",
    "unconfirmed_b_modules",
]
