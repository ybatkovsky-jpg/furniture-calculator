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
DIAGNOSTIC_MODULES_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02"
    / "contour_b_modules_2026-12-15.json"
)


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


# ---------------------------------------------------------------------------
# Диагностическая сборка B из пяти ранее испытанных библиотечных конструкций.
# Используются только выгрузки reload после проверенного resize-механизма.
# ---------------------------------------------------------------------------

def load_library_bundle(path: str | Path | None = None) -> dict:
    target = Path(path) if path is not None else DIAGNOSTIC_MODULES_PATH
    data = deepcopy(__import__("json").loads(target.read_text(encoding="utf-8")))
    if not isinstance(data.get("modules"), list) or not data["modules"]:
        raise TypeError("в библиотечном пакете B нет modules")
    return data


def library_price_matches() -> list[dict]:
    """PriceMatch библиотечных материалов к действующему прайсу.

    Это общий базис сравнения с A: ЛДСП 16 -> LAMARTY однотон, фасад 16 ->
    EVOGLOSS 16, ЛДВП 4 -> ХДФ 3 (различие толщины фиксируется в note).
    """
    return [
        {
            "source_name": "ЛДСП 16мм\rLDSP/16",
            "source_category": "ldsp", "source_unit": "лист",
            "price_item_id": 302, "grade": "confirmed",
            "confirmed_by": "library_project_price_basis",
            "note": "библиотечная ЛДСП 16 мм оценена по LAMARTY однотон (A)",
        },
        {
            "source_name": "Фасад 16мм\rF/16",
            "source_category": "facades", "source_unit": "лист",
            "price_item_id": 307, "grade": "confirmed",
            "confirmed_by": "library_project_price_basis",
            "note": "библиотечный фасад 16 мм -> EVOGLOSS 16мм",
        },
        {
            "source_name": "ЛДВП 04мм\rLDVP/04",
            "source_category": "hdf", "source_unit": "лист",
            "price_item_id": 305, "grade": "confirmed",
            "confirmed_by": "library_project_price_basis",
            "note": "ЛДВП 4 мм библиотеки -> ХДФ 3 мм прайса; разница толщины 1 мм зафиксирована",
        },
    ]


def build_library_spec(bundle: dict):
    from app.services.bazis_spec import BazisSpec

    panels = []
    for module in bundle.get("modules") or []:
        for index, panel in enumerate(module.get("panels") or []):
            panels.append({
                "type": "Панель",
                "name": str(panel.get("name") or ""),
                "code": None,
                "part_code": None,
                "source_path": f"lib.{module.get('id')}.{index}",
                "source_index": index,
                "material": str(panel.get("material") or ""),
                "length_mm": float(panel.get("w") or 0),
                "width_mm": float(panel.get("h") or 0),
                "thickness_mm": float(panel.get("t") or 0),
                "quantity": 1,
                "edges": [],
                "holes": None,
                "contour": None,
                "texture_orientation": None,
                "extra_materials": [],
                "variant_material": None,
                "operations": [],
                "purchase_verified": False,
                "library_module": module.get("id"),
                "library_real_module": module.get("real_module_id"),
            })
    return BazisSpec(
        project={
            "name": "REAL-KITCHEN-02 contour B (library diagnostic)",
            "number": "REAL-KITCHEN-02-B",
            "version": "contour-b-library-1.0",
            "production_verified": False,
        },
        products=[{
            "name": "REAL-KITCHEN-02 — библиотечная сборка B",
            "article": None, "position": None, "quantity": 1,
            "panels": panels, "other_objects": [],
            "extra_materials": [], "operations": [],
            "object_inventory": [],
        }],
        warnings=[
            "B собрана из диагностических reload-выгрузок библиотечных конструкций",
            "кромки/сверловка/соединения библиотечных модулей требуют приёмки технологом",
        ],
    )


def assemble_diagnostic_contour_b(
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    bundle: dict | None = None,
    job_id: str = "real-kitchen-02-b-library",
) -> dict:
    """Собрать B из reload-выгрузок пяти проверенных resize-конструкций."""
    bundle = bundle if bundle is not None else load_library_bundle()
    spec = build_library_spec(bundle)
    from app.services.bazis_real_kitchen_a import empty_selections
    from app.services.bazis_tier_estimate import tier_estimate

    row = tier_estimate(
        spec,
        tier_key="base",
        catalog=catalog,
        hardware_counts={},
        job_id=job_id,
        selections=empty_selections(),
        policy=policy,
        matches=library_price_matches(),
    )
    row.update({
        "contour": "B",
        "status": "diagnostic_library",
        "used_verified_library": True,
        "production_verified": False,
        "experimental_fallback": False,
        "library_modules": [
            {
                "id": module.get("id"),
                "construction_id": module.get("construction_id"),
                "source_file": module.get("source_file"),
                "source_sha256": module.get("source_sha256"),
                "reload_job": module.get("reload_job"),
                "axis": module.get("axis"),
                "delta_mm": module.get("delta_mm"),
                "measured_mm": module.get("measured_mm"),
                "real_module_id": module.get("real_module_id"),
                "panel_count": len(module.get("panels") or []),
            }
            for module in bundle.get("modules") or []
        ],
        "panel_count": len(spec.products[0]["panels"]),
        "note": (
            "Диагностическая сборка B из библиотечных reload-выгрузок; "
            "не производственная приёмка."
        ),
    })
    client = row.setdefault("client_price", {})
    client.update({
        "available": False,
        "status": "blocked",
        "amount_cash": None,
        "amount_noncash": None,
    })
    return row


def compare_b_with_a(
    b_result: dict,
    registry: dict,
    a_result: dict | None = None,
) -> dict:
    """Сопоставить B с исходной деталировкой A по ролям, размерам, количествам, стоимости."""
    from collections import Counter

    from app.services.bazis_real_kitchen_a import detail_role

    a_units: list[dict] = []
    for row in registry["rows"]:
        for _ in range(int(float(row["quantity"]))):
            a_units.append({
                "role": detail_role(row) or "unclassified",
                "dimensions": (
                    round(float(row["width_mm"]), 2),
                    round(float(row["height_mm"]), 2),
                    round(float(row["thickness_mm"]), 2),
                ),
                "material": row["material"],
            })
    b_spec_panels = []
    for module in b_result.get("library_modules") or []:
        bundle = load_library_bundle()
        for item in bundle["modules"]:
            if item["id"] == module["id"]:
                for panel in item.get("panels") or []:
                    from app.services.bazis_tier_estimate import panel_role
                    b_spec_panels.append({
                        "role": panel_role(
                            str(panel.get("material") or ""),
                            panel.get("t"), str(panel.get("name") or ""),
                        ) or "unclassified",
                        "dimensions": (
                            round(float(panel.get("w") or 0), 2),
                            round(float(panel.get("h") or 0), 2),
                            round(float(panel.get("t") or 0), 2),
                        ),
                        "material": panel.get("material"),
                        "module": item.get("id"),
                    })
                break
    a_size = Counter(unit["dimensions"] for unit in a_units)
    b_size = Counter(unit["dimensions"] for unit in b_spec_panels)
    matched = sum(min(a_size[key], b_size[key]) for key in set(a_size) | set(b_size))
    a_roles = Counter(unit["role"] for unit in a_units)
    b_roles = Counter(unit["role"] for unit in b_spec_panels)
    a_materials = Counter(unit["material"] for unit in a_units)
    b_materials = Counter(unit["material"] for unit in b_spec_panels)
    return {
        "project": "REAL-KITCHEN-02",
        "A": {
            "panels": len(a_units),
            "role_counts": dict(a_roles),
            "material_counts": dict(a_materials),
            "purchase_known": (a_result or {}).get("financial", {}).get(
                "purchase_known", 0
            ),
        },
        "B": {
            "panels": len(b_spec_panels),
            "role_counts": dict(b_roles),
            "material_counts": dict(b_materials),
            "purchase_known": b_result.get("financial", {}).get(
                "purchase_known", 0
            ),
        },
        "dimensions": {
            "B_panels": len(b_spec_panels),
            "exact_size_matches_A_units": matched,
            "B_unmatched_units": len(b_spec_panels) - matched,
            "A_unmatched_units": len(a_units) - matched,
            "B_sizes": [
                {"size_mm": list(key), "count": value}
                for key, value in sorted(b_size.items())
            ],
        },
        "cost": {
            "A_known": (a_result or {}).get("financial", {}).get(
                "purchase_known", 0
            ),
            "B_known": b_result.get("financial", {}).get("purchase_known", 0),
            "difference": round(
                float(b_result.get("financial", {}).get("purchase_known", 0) or 0)
                - float((a_result or {}).get("financial", {}).get(
                    "purchase_known", 0) or 0),
                2,
            ),
            "note": "Суммы частичные: B не содержит кромок и части цен библиотечных материалов.",
        },
        "note": (
            "B — диагностическая сборка из пяти испытанных библиотечных конструкций; "
            "размеры/набор модулей не совпадают с REAL-KITCHEN-02, расхождения показаны явно."
        ),
    }
