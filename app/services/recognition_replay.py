"""Повторная обработка сохранённых наблюдений без вызова vision-модели.

Поток:

    сохранённый JSON (facades/kind/bbox/drawer_indices/...)
        -> наблюдения (observation_grouping)
        -> корпуса и дочерние элементы (без размеров)
        -> подтверждённые Ш/В/Г менеджера
        -> метрические RecognizedModule для калькулятора.

Здесь нет сетевых вызовов. Любая ошибка размеров возвращает черновик с
`unresolved`, а не выдумывает миллиметры.
"""

from __future__ import annotations

import json
import logging
from math import isfinite
from pathlib import Path
from statistics import median
from typing import Any

from app.services.observation_grouping import (
    CarcassGroup,
    FrontObservation,
    group_raw_observation,
)

logger = logging.getLogger(__name__)

MAX_SINGLE_CARCASS_WIDTH_MM = 1200


def _positive(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(number) or number <= 0:
        return None
    return number


def _group_width(group: CarcassGroup) -> int:
    scales = [
        child.width_mm / child.bbox_w_pct
        for child in group.children
        if child.width_mm > 0 and child.bbox_w_pct > 0
    ]
    if group.has_geometry and scales:
        return max(1, round(group.width_pct * median(scales)))
    total = sum(max(0, int(child.width_mm or 0)) for child in group.children)
    if total:
        return total
    if scales:
        return max(1, round(group.width_pct * median(scales)))
    return 0


def _group_height(group: CarcassGroup) -> int:
    scales = [
        child.height_mm / child.bbox_h_pct
        for child in group.children
        if child.height_mm > 0 and child.bbox_h_pct and child.bbox_h_pct > 0
    ]
    if group.has_geometry and scales:
        return max(1, round(group.height_pct * median(scales)))
    values = [
        int(child.height_mm) for child in group.children if child.height_mm > 0
    ]
    if values:
        return max(1, round(sum(values) / len(values)))
    return 0


def _is_side_by_side(group: CarcassGroup) -> bool:
    """Есть ли у группы горизонтально разнесённые дочерние элементы."""
    children = group.children
    if len(children) < 2:
        return False
    if not group.has_geometry:
        return True
    for i, first in enumerate(children):
        for second in children[i + 1:]:
            overlap = min(first.x1, second.x1) - max(
                first.bbox_x_pct, second.bbox_x_pct
            )
            if overlap <= min(first.bbox_w_pct, second.bbox_w_pct) * 0.3:
                return True
    return False


def _split_wide_group(
    group: CarcassGroup,
    max_width: int,
    *,
    allow_wide: bool,
) -> list[CarcassGroup]:
    width = _group_width(group)
    if (
        allow_wide
        or width <= max_width
        or group.has_geometry
        or not _is_side_by_side(group)
    ):
        return [group]
    ordered = sorted(
        group.children,
        key=lambda item: (
            item.bbox_x_pct,
            item.bbox_y_pct if item.bbox_y_pct is not None else 0.0,
        ),
    )
    chunks: list[list[FrontObservation]] = []
    current: list[FrontObservation] = []
    current_width = 0
    for child in ordered:
        child_width = _child_width(child, group)
        if current and current_width + child_width > max_width:
            chunks.append(current)
            current = []
            current_width = 0
        current.append(child)
        current_width += child_width
    if current:
        chunks.append(current)
    if len(chunks) <= 1:
        return [group]
    return [
        CarcassGroup(
            zone=group.zone,
            children=chunk,
            explicit=group.explicit,
            confirmed_type=group.confirmed_type,
            notes=list(group.notes) + [
                "ряд шире 1200 мм разделён на корпуса — подтвердите, если это один широкий корпус"
            ],
        )
        for chunk in chunks
    ]


def _child_width(child: FrontObservation, group: CarcassGroup) -> int:
    if child.width_mm > 0:
        return int(child.width_mm)
    scales = [
        item.width_mm / item.bbox_w_pct
        for item in group.children
        if item.width_mm > 0 and item.bbox_w_pct > 0
    ]
    if scales and child.bbox_w_pct > 0:
        return round(child.bbox_w_pct * median(scales))
    return 0


def _module_depth(group: CarcassGroup, rules: Any) -> int:
    if group.zone == "upper":
        return int(getattr(rules, "default_depth_upper", 320) or 320)
    return int(getattr(rules, "default_depth_lower", 560) or 560)


def recognized_modules_from_groups(
    groups: list[CarcassGroup],
    *,
    zone_type: str | None = None,
    max_single_width: int = MAX_SINGLE_CARCASS_WIDTH_MM,
    allow_wide_carcass: bool = False,
    notes_by_group: dict[int, list[str]] | None = None,
) -> list[Any]:
    """Превратить геометрические корпуса в RecognizedModule.

    `RecognizedModule.children` хранит все исходные наблюдения, включая
    ящики, ниши, технику и панели, чтобы ни один элемент не исчезал.
    """
    from app.services.furniture_defaults import get_rules
    from app.services.image_analyzer import RecognizedModule

    rules = get_rules(zone_type)
    modules: list[Any] = []
    for group_index, source_group in enumerate(groups):
        for group in _split_wide_group(
            source_group, max_single_width, allow_wide=allow_wide_carcass
        ):
            if not group.children and not group.confirmed_bbox:
                continue
            width = _group_width(group)
            height = _group_height(group)
            depth = _module_depth(group, rules)
            module_type = group.module_type_hint
            has_glass = group.glass_count > 0
            door_count = group.door_count
            drawer_count = group.drawer_count
            notes = list(group.notes)
            notes.extend((notes_by_group or {}).get(group_index, []))
            if door_count == 0 and group.niche_count:
                notes.append("открытый корпус/ниша — фасадов нет, подтвердите назначение")
            if group.appliance_count:
                notes.append(
                    f"встроенная техника: {group.appliance_count} элем."
                )
            if group.panel_count and door_count == 0:
                notes.append("декоративная панель без распашных дверей")
            if door_count == 0 and drawer_count > 0:
                notes.append("корпус только с ящиками — не исключён из расчёта")
            if group.confirmed_type:
                module_type = group.confirmed_type
            is_corner = module_type == "corner" or group.has_corner
            if is_corner:
                module_type = "corner"
                depth = width

            facade_type = "glass" if has_glass else "doors"
            facades = (
                {"count": door_count, "type": facade_type}
                if door_count > 0
                else {"count": 0, "type": "none"}
            )
            drawer_value = {"count": drawer_count} if drawer_count > 0 else None
            bbox = group.bbox_dict()
            # Совместимость с прежним контрактом RecognizedModule.bbox.
            if bbox.get("source") == "observation_geometry":
                bbox["source"] = "facade_bbox"
            modules.append(RecognizedModule(
                type=module_type,
                width=width,
                depth=depth,
                height=height,
                quantity=1,
                has_glass=has_glass,
                facades=facades,
                drawers=drawer_value,
                shelves=0,
                niches=group.niche_count or None,
                is_corner=is_corner,
                bbox=bbox,
                source="facade_bbox",
                element_kind="carcass",
                needs_confirmation=True,
                notes="; ".join(dict.fromkeys(notes)) if notes else None,
                children=[child.child_dict() for child in group.children],
            ))
    return modules


def _scale_observations(
    groups: list[CarcassGroup],
    *,
    width_mm: float,
    height_mm: float,
    depth_mm: float,
    zone_type: str | None = None,
) -> dict[str, Any]:
    """Назначить дочерним элементам метрические размеры по общему габариту.

    Горизонтальный масштаб — по сумме ширин корпусов (без межкорпусных
    щелей), вертикальный — по высоте самого высокого корпуса и общей
    вертикальной полосе наблюдений. Размеры не подменяются стандартами.
    """
    with_children = [group for group in groups if group.children]
    if not with_children:
        return {}
    width_span = sum(max(0.0, group.width_pct) for group in with_children)
    if width_span <= 0:
        return {}
    x_scale = float(width_mm) / width_span

    vertical_groups = [group for group in with_children if group.has_geometry]
    if vertical_groups:
        top = min(
            min(child.bbox_y_pct or 0.0 for child in group.children)
            for group in vertical_groups
        )
        bottom = max(
            max(child.y1 or 0.0 for child in group.children)
            for group in vertical_groups
        )
        vertical_span = bottom - top
        y_scale = float(height_mm) / vertical_span if vertical_span > 0 else 0.0
    else:
        y_scale = 0.0

    for group in with_children:
        for child in group.children:
            child.width_mm = max(1, round(child.bbox_w_pct * x_scale))
            if y_scale > 0 and child.bbox_h_pct:
                child.height_mm = max(1, round(child.bbox_h_pct * y_scale))
            elif y_scale > 0:
                child.height_mm = max(1, round(height_mm))
            else:
                child.height_mm = 0
    return {
        "x_scale_mm_per_pct": x_scale,
        "y_scale_mm_per_pct": y_scale,
        "width_span_pct": width_span,
    }


def reprocess_observation(
    raw: dict[str, Any],
    *,
    width_mm: Any = None,
    height_mm: Any = None,
    depth_mm: Any = None,
    zone_type: str | None = None,
    allow_wide_carcass: bool = False,
) -> dict[str, Any]:
    """Пересчитать сохранённые наблюдения без обращения к нейросети."""
    if not isinstance(raw, dict):
        raise TypeError("сохранённое наблюдение должно быть JSON-объектом")
    merges: list[dict[str, Any]] = []
    groups, accounting = group_raw_observation(raw, explained_merges=merges)
    zone = str(zone_type or raw.get("zone_type") or "").strip() or None

    dimensions = {
        "width_mm": _positive(width_mm),
        "height_mm": _positive(height_mm),
        "depth_mm": _positive(depth_mm),
    }
    unresolved: list[str] = []
    warnings: list[str] = []
    if dimensions["width_mm"] is None:
        unresolved.append("total_width_mm")
    if dimensions["height_mm"] is None:
        unresolved.append("total_height_mm")
    if dimensions["depth_mm"] is None:
        unresolved.append("depth_mm")
    if dimensions["width_mm"] is None:
        for group in groups:
            for child in group.children:
                child.width_mm = 0
    if dimensions["height_mm"] is None:
        for group in groups:
            for child in group.children:
                child.height_mm = 0

    scaling: dict[str, Any] = {}
    modules: list[Any] = []
    if not unresolved:
        assert dimensions["width_mm"] is not None
        assert dimensions["height_mm"] is not None
        scaling = _scale_observations(
            groups,
            width_mm=dimensions["width_mm"],
            height_mm=dimensions["height_mm"],
            depth_mm=dimensions["depth_mm"],
            zone_type=zone,
        )
        if not scaling:
            unresolved.append("carcass_boundaries")
        else:
            modules = recognized_modules_from_groups(
                groups,
                zone_type=zone,
                allow_wide_carcass=allow_wide_carcass,
            )
            if dimensions["depth_mm"] is not None:
                for module in modules:
                    if module.type != "corner":
                        module.depth = round(dimensions["depth_mm"])
            if not modules:
                unresolved.append("carcass_boundaries")
            # Проверка суммы ширин корпусов против введённого габарита.
            total_module_width = sum(int(module.width or 0) for module in modules)
            if (
                dimensions["width_mm"]
                and abs(total_module_width - dimensions["width_mm"]) > 50
            ):
                warnings.append(
                    "сумма ширин корпусов "
                    f"{total_module_width} мм отличается от габарита "
                    f"{int(dimensions['width_mm'])} мм"
                )
            wide = [
                int(module.width or 0) for module in modules
                if int(module.width or 0) > 1200
            ]
            if wide:
                warnings.append(
                    "корпуса шире 1200 мм по геометрии наблюдений: "
                    f"{wide} — проверьте границы корпусов"
                )

    if unresolved and not modules:
        status = "needs_dimensions"
    else:
        status = "ready"

    from app.services.recognition_cache import module_to_dict

    module_dicts = [module_to_dict(module) for module in modules]
    object_drafts = []
    for number, group in enumerate(groups, start=1):
        draft = group.as_draft()
        draft["id"] = f"C{number}"
        if scaling:
            scales = [
                child.width_mm / child.bbox_w_pct
                for child in group.children
                if child.width_mm > 0 and child.bbox_w_pct > 0
            ]
            width = (
                round(group.width_pct * median(scales))
                if group.has_geometry and scales
                else sum(child.width_mm for child in group.children)
            )
            height = (
                round(group.height_pct * median([
                    child.height_mm / child.bbox_h_pct
                    for child in group.children
                    if child.height_mm > 0 and child.bbox_h_pct and child.bbox_h_pct > 0
                ]))
                if group.has_geometry and any(
                    child.height_mm > 0 and child.bbox_h_pct
                    for child in group.children
                )
                else 0
            )
            draft["width_mm"] = int(width)
            draft["height_mm"] = int(height)
            draft["depth_mm"] = (
                int(dimensions["depth_mm"])
                if dimensions["depth_mm"] is not None else None
            )
        else:
            draft["width_mm"] = None
            draft["height_mm"] = None
            draft["depth_mm"] = None
        object_drafts.append(draft)

    result = {
        "status": status,
        "scale_ok": status == "ready",
        "can_issue_kp": False,
        "requires_manager_confirmation": True,
        "dimensions": dimensions,
        "zone_type": zone,
        "objects": object_drafts,
        "modules": module_dicts,
        "results_are_editable": True,
        "observation_accounting": accounting,
        "boundary_merges": merges,
        "scaling": scaling,
        "unresolved": unresolved,
        "warnings": warnings,
        "raw_observation": raw,
    }
    return result


def load_saved_observation(run_directory: Path) -> dict[str, Any] | None:
    """Найти сохранённый ответ модели в каталоге трассы."""
    candidates = [
        run_directory / "files" / "parsed_response.json",
        run_directory / "files" / "unscaled_draft.json",
    ]
    for path in candidates:
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
            else:
                continue
        except (OSError, ValueError) as exc:
            logger.warning("Не удалось прочитать наблюдение %s: %s", path, exc)
            continue
        if not isinstance(data, dict):
            continue
        if isinstance(data.get("raw_observation"), dict):
            raw = data["raw_observation"]
            if isinstance(raw.get("facades"), list):
                return raw
        if isinstance(data.get("facades"), list):
            return data
    return None


__all__ = [
    "MAX_SINGLE_CARCASS_WIDTH_MM",
    "load_saved_observation",
    "recognized_modules_from_groups",
    "reprocess_observation",
]
