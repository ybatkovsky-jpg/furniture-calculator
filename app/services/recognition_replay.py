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
ROW_KEYS = ("lower", "upper", "penal")
PROJECTION_GAP_PCT = 12.0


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


def _group_height(
    group: CarcassGroup,
    row_heights_mm: dict[str, int] | None = None,
) -> int:
    if row_heights_mm and group.zone in row_heights_mm:
        return int(row_heights_mm[group.zone])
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


def _group_geometry(group: CarcassGroup) -> dict[str, float] | None:
    """x/w/y/h корпуса в процентах, если геометрия полная."""
    if not group.children or not group.has_geometry:
        return None
    left = min(child.bbox_x_pct for child in group.children)
    right = max(child.x1 for child in group.children)
    top = min(child.bbox_y_pct or 0.0 for child in group.children)
    bottom = max(child.y1 or 0.0 for child in group.children)
    return {
        "x": left, "w": right - left, "y": top, "h": bottom - top,
        "bottom": bottom, "top": top,
    }


def _same_baseline(first: dict[str, float], second: dict[str, float]) -> bool:
    tolerance = max(
        2.0,
        0.10 * min(first["h"], second["h"]),
    )
    return abs(first["bottom"] - second["bottom"]) <= tolerance


def _horizontal_chains(
    groups: list[CarcassGroup],
) -> list[list[int]]:
    """Горизонтальные ряды по общей нижней линии.

    Верхний и нижний ряд кухни имеют разные нижние линии и поэтому никогда
    не складываются в одну цепочку. Высокий пенал у боковой стены имеет
    общую нижнюю линию с нижним рядом и остаётся в его цепочке.
    """
    geometries = {
        index: _group_geometry(group)
        for index, group in enumerate(groups)
    }
    parent = {index: index for index in range(len(groups))}

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for i, first in enumerate(groups):
        geometry_first = geometries[i]
        if geometry_first is None:
            continue
        for j in range(i + 1, len(groups)):
            geometry_second = geometries[j]
            if geometry_second is None:
                continue
            if not _same_baseline(geometry_first, geometry_second):
                continue
            # Разрывы X внутри одной нижней линии — это разные проекции
            # одного ряда; их разделит _projection_clusters, а не цепочка.
            union(i, j)
    chains: dict[int, list[int]] = {}
    for index in range(len(groups)):
        chains.setdefault(find(index), []).append(index)
    return sorted(
        chains.values(),
        key=lambda chain: (
            min(groups[index].zone == "lower" for index in chain),
            max(
                (
                    _group_geometry(groups[index]) or {}
                ).get("w", 0.0)
                for index in chain
            ),
        ),
        reverse=True,
    )


def _projection_clusters(
    groups: list[CarcassGroup],
    chain: list[int],
) -> list[list[int]]:
    """Раз разрезать ряд на отдельные проекции по широким разрывам X."""
    ordered = sorted(
        chain,
        key=lambda index: (
            _group_geometry(groups[index]) or {}
        ).get("x", 0.0),
    )
    clusters: list[list[int]] = []
    for index in ordered:
        geometry = _group_geometry(groups[index])
        if not clusters:
            clusters.append([index])
            continue
        previous_index = clusters[-1][-1]
        previous = _group_geometry(groups[previous_index])
        if geometry is None or previous is None:
            clusters[-1].append(index)
            continue
        gap = geometry["x"] - (previous["x"] + previous["w"])
        if gap > PROJECTION_GAP_PCT:
            clusters.append([index])
        else:
            clusters[-1].append(index)
    return clusters


def _select_primary_projection(
    groups: list[CarcassGroup],
    width_anchor: float | None,
) -> tuple[set[int], list[dict[str, Any]]]:
    """Оставить по одной проекции на ряд, не суммируя виды между собой."""
    primary: set[int] = set()
    metadata: list[dict[str, Any]] = []
    for chain in _horizontal_chains(groups):
        clusters = _projection_clusters(groups, chain)
        widths = [
            sum(
                (_group_geometry(groups[index]) or {}).get("w", 0.0)
                for index in cluster
            )
            for cluster in clusters
        ]
        # Ширины здесь ещё в процентах листа: сравнивать их с мм-якорем
        # нельзя. Главная проекция — самая широкая; остальные виды
        # сохраняются в черновике, но не суммируются в размерную цепочку.
        chosen = max(range(len(clusters)), key=lambda position: widths[position])
        primary.update(clusters[chosen])
        metadata.append({
            "chain": chain,
            "clusters": [
                {
                    "groups": cluster,
                    "width_pct": round(widths[position], 3),
                    "selected": position == chosen,
                }
                for position, cluster in enumerate(clusters)
            ],
        })
    return primary, metadata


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
            origin="proposed",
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
    row_heights_mm: dict[str, int] | None = None,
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
            # Витрина: одна наблюдённая стеклянная поверхность шириной
            # от 600 мм в верхнем ряду по правилу модуля-витрины — две
            # стеклянные створки. Решение помечается как требующее
            # подтверждения, исходное наблюдение не теряется.
            door_children = [
                child for child in group.children if child.is_door_like
            ]
            if (
                width >= 600
                and group.zone == "upper"
                and len(door_children) == 1
                and (
                    door_children[0].kind == "glass"
                    or door_children[0].is_glass
                )
                and not any(
                    child.kind in {"drawer", "niche", "appliance"}
                    for child in group.children
                )
                and door_children[0].bbox_w_pct > 0
                and door_children[0].bbox_h_pct is not None
            ):
                original = door_children[0]
                half_width_pct = original.bbox_w_pct / 2.0
                half_width_mm = (
                    max(1, round(original.width_mm / 2.0))
                    if original.width_mm > 0 else 0
                )
                clone = FrontObservation(
                    index=original.index,
                    zone=original.zone,
                    kind=original.kind,
                    bbox_x_pct=original.bbox_x_pct + half_width_pct,
                    bbox_w_pct=half_width_pct,
                    bbox_y_pct=original.bbox_y_pct,
                    bbox_h_pct=original.bbox_h_pct,
                    width_mm=half_width_mm,
                    height_mm=original.height_mm,
                    is_glass=original.is_glass,
                    is_corner=original.is_corner,
                    drawer_count=0,
                    carcass_id=original.carcass_id,
                    opening=original.opening,
                    synthetic=True,
                    source_index=original.source_index,
                    origin="proposed",
                )
                original.bbox_w_pct = half_width_pct
                original.width_mm = half_width_mm
                # Исходное наблюдение также становится программным
                # предложением: это уже половина, а не то, что увидела модель.
                original.synthetic = True
                original.origin = "proposed"
                group.children.append(clone)
                group.notes.append(
                    "витрина: одна стеклянная поверхность шириной ≥600 мм "
                    "разделена на две створки по правилу витрины — подтвердите"
                )
            height = _group_height(group, row_heights_mm)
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
            module_origins = {child.origin for child in group.children}
            if group.origin == "confirmed" or group.confirmed_type:
                module_origin = "confirmed"
            elif "proposed" in module_origins or group.origin == "proposed" or any(
                child.synthetic for child in group.children
            ):
                module_origin = "proposed"
            else:
                module_origin = "recognized"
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
                origin=module_origin,
            ))
    return modules


def _scale_observations(
    groups: list[CarcassGroup],
    *,
    width_mm: float,
    height_mm: float,
    depth_mm: float,
    zone_type: str | None = None,
    row_widths_mm: dict[str, float] | None = None,
    row_heights_mm: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Назначить миллиметры по отдельным привязкам рядов.

    Главное отличие от этапа 6: верхние и нижние корпуса больше не
    складываются в одну горизонтальную цепочку. Сначала ряды разделяются
    по общей нижней линии (а не по одной только зоне модели), затем каждый
    ряд получает свою размерную привязку, если она подтверждена. Вторые
    проекции одного ряда исключаются из суммы, но остаются в черновике.
    """
    row_widths = {
        zone: value for zone, value in (row_widths_mm or {}).items()
        if value is not None and value > 0
    }
    row_heights = {
        zone: value for zone, value in (row_heights_mm or {}).items()
        if value is not None and value > 0
    }
    width_anchor = width_mm or (
        max(row_widths.values()) if row_widths else None
    )
    primary_indices, projection_metadata = _select_primary_projection(
        groups, width_anchor
    )
    primary_indices = {
        index for index in primary_indices
        if groups[index].children and (
            _group_geometry(groups[index]) is not None
            or groups[index].zone in row_heights
        )
    }
    if not primary_indices:
        return {}
    primary_groups = [
        groups[index] for index in sorted(primary_indices)
    ]

    # Горизонтальный масштаб: общий якорь относится к самому широкому
    # первичному ряду, а не к сумме всех рядов.
    chains = _horizontal_chains(primary_groups)
    global_x_scale: float | None = None
    if width_mm:
        chain_widths = [
            sum(
                (_group_geometry(primary_groups[index]) or {}).get("w", 0.0)
                for index in chain
            )
            for chain in chains
        ]
        widest_chain = max(range(len(chains)), key=lambda i: chain_widths[i])
        if chain_widths[widest_chain] > 0:
            global_x_scale = float(width_mm) / chain_widths[widest_chain]
        else:
            # Старые ответы без y/h не дают геометрии ряда. Масштаб по
            # сумме доступных ширин — тот же путь, что и у scale_calc;
            # иначе основной проход и повторная обработка расходились.
            fallback_span = sum(
                max(0.0, group.width_pct) for group in primary_groups
            )
            if fallback_span > 0:
                global_x_scale = float(width_mm) / fallback_span

    zone_x_scales: dict[str, float | None] = {}
    for zone in ROW_KEYS:
        if zone in row_widths:
            span = sum(
                max(0.0, group.width_pct)
                for group in primary_groups
                if group.zone == zone
            )
            zone_x_scales[zone] = (
                row_widths[zone] / span if span > 0 else None
            )
        else:
            zone_x_scales[zone] = global_x_scale

    # Вертикальные привязки: подтверждённая высота ряда сильнее общей
    # высоты листа; без неё остаётся прежний общий масштаб по геометрии.
    global_y_scale: float | None = None
    if height_mm:
        vertical_groups = [
            group for group in primary_groups if group.has_geometry
        ]
        if vertical_groups:
            top = min(
                min(child.bbox_y_pct or 0.0 for child in group.children)
                for group in vertical_groups
            )
            bottom = max(
                max(child.y1 or 0.0 for child in group.children)
                for group in vertical_groups
            )
            if bottom > top:
                global_y_scale = float(height_mm) / (bottom - top)

    unresolved_zones: set[str] = set()
    for group in primary_groups:
        x_scale = zone_x_scales.get(group.zone)
        if not x_scale:
            unresolved_zones.add(f"width_mm_{group.zone}")
        row_height = row_heights.get(group.zone)
        group_y_scale = global_y_scale
        if row_height:
            group_y_scale = (
                row_height / group.height_pct
                if group.height_pct > 0 else None
            )
        elif not global_y_scale:
            unresolved_zones.add(f"height_mm_{group.zone}")
        for child in group.children:
            if x_scale:
                child.width_mm = max(
                    1, round(child.bbox_w_pct * x_scale)
                )
            else:
                child.width_mm = 0
            if group_y_scale and child.bbox_h_pct:
                child.height_mm = max(
                    1, round(child.bbox_h_pct * group_y_scale)
                )
            elif row_height:
                child.height_mm = max(1, round(row_height))
            elif global_y_scale:
                child.height_mm = max(1, round(height_mm))
            else:
                child.height_mm = 0

    return {
        "primary_groups": sorted(primary_indices),
        "projections": projection_metadata,
        "row_widths_mm": row_widths,
        "row_heights_mm": row_heights,
        "x_scales_mm_per_pct": zone_x_scales,
        "global_x_scale_mm_per_pct": global_x_scale,
        "global_y_scale_mm_per_pct": global_y_scale,
        "width_span_pct": sum(
            max(0.0, group.width_pct) for group in primary_groups
        ),
        "unresolved_zones": sorted(unresolved_zones),
        "width_anchor_mm": width_anchor,
    }


def reprocess_observation(
    raw: dict[str, Any],
    *,
    width_mm: Any = None,
    height_mm: Any = None,
    depth_mm: Any = None,
    lower_width_mm: Any = None,
    upper_width_mm: Any = None,
    penal_width_mm: Any = None,
    lower_height_mm: Any = None,
    upper_height_mm: Any = None,
    penal_height_mm: Any = None,
    row_widths: dict[str, Any] | None = None,
    row_heights: dict[str, Any] | None = None,
    row_overrides: dict[str, Any] | None = None,
    zone_type: str | None = None,
    allow_wide_carcass: bool = False,
    depth_required: bool = True,
) -> dict[str, Any]:
    """Пересчитать сохранённые наблюдения без обращения к нейросети."""
    if not isinstance(raw, dict):
        raise TypeError("сохранённое наблюдение должно быть JSON-объектом")
    merges: list[dict[str, Any]] = []
    groups, accounting = group_raw_observation(raw, explained_merges=merges)
    zone = str(zone_type or raw.get("zone_type") or "").strip() or None

    if isinstance(row_overrides, dict):
        for key, value in row_overrides.items():
            text = str(key).strip()
            if text.upper().startswith("C") and text[1:].isdigit():
                position = int(text[1:]) - 1
            elif text.isdigit():
                position = int(text) - 1
            else:
                continue
            if not (0 <= position < len(groups)):
                continue
            target = groups[position]
            data = value if isinstance(value, dict) else {"zone": value}
            new_zone = str(data.get("zone") or "").strip().lower()
            if new_zone in ROW_KEYS:
                target.zone = new_zone
            new_type = str(data.get("type") or "").strip().lower()
            if new_type:
                target.confirmed_type = new_type
            if data.get("notes"):
                target.notes.append(str(data["notes"]))
            # Ручная правка строки/типа — подтверждение менеджера.
            target.origin = "confirmed"

    def resolved_row(
        flat: Any,
        nested: dict[str, Any] | None,
        row: str,
    ) -> float | None:
        value = flat
        if value is None and isinstance(nested, dict):
            value = nested.get(row)
        return _positive(value)

    row_width_map = {
        "lower": resolved_row(lower_width_mm, row_widths, "lower") or 0.0,
        "upper": resolved_row(upper_width_mm, row_widths, "upper") or 0.0,
        "penal": resolved_row(penal_width_mm, row_widths, "penal") or 0.0,
    }
    row_height_map = {
        "lower": resolved_row(lower_height_mm, row_heights, "lower") or 0.0,
        "upper": resolved_row(upper_height_mm, row_heights, "upper") or 0.0,
        "penal": resolved_row(penal_height_mm, row_heights, "penal") or 0.0,
    }
    row_width_map = {key: value for key, value in row_width_map.items() if value}
    row_height_map = {
        key: value for key, value in row_height_map.items() if value
    }
    present_zones = {group.zone for group in groups if group.children}

    dimensions = {
        "width_mm": _positive(width_mm),
        "height_mm": _positive(height_mm),
        "depth_mm": _positive(depth_mm),
        "row_widths_mm": row_width_map,
        "row_heights_mm": row_height_map,
    }
    unresolved: list[str] = []
    warnings: list[str] = []
    if depth_required and dimensions["depth_mm"] is None:
        unresolved.append("depth_mm")
    if dimensions["width_mm"] is None:
        missing_width_zones = [
            present_zone for present_zone in sorted(present_zones)
            if present_zone not in row_width_map
        ]
        if missing_width_zones:
            unresolved.append("total_width_mm")
            for present_zone in missing_width_zones:
                unresolved.append(f"width_mm_{present_zone}")
    if dimensions["height_mm"] is None:
        missing_height_zones = [
            present_zone for present_zone in sorted(present_zones)
            if present_zone not in row_height_map
        ]
        if missing_height_zones:
            unresolved.append("total_height_mm")
            for present_zone in missing_height_zones:
                unresolved.append(f"height_mm_{present_zone}")

    scaling: dict[str, Any] = {}
    modules: list[Any] = []
    if not unresolved:
        scaling = _scale_observations(
            groups,
            width_mm=float(dimensions["width_mm"] or 0.0),
            height_mm=float(dimensions["height_mm"] or 0.0),
            depth_mm=float(dimensions["depth_mm"] or 0.0),
            zone_type=zone,
            row_widths_mm=row_width_map,
            row_heights_mm=row_height_map,
        )
        if not scaling:
            unresolved.append("carcass_boundaries")
        else:
            unresolved.extend(scaling.get("unresolved_zones") or [])
            primary_indices = set(scaling.get("primary_groups") or [])
            primary_groups = [
                groups[index] for index in sorted(primary_indices)
            ]
            modules = recognized_modules_from_groups(
                primary_groups,
                zone_type=zone,
                allow_wide_carcass=allow_wide_carcass,
                row_heights_mm={
                    key: round(value)
                    for key, value in row_height_map.items()
                },
            )
            if dimensions["depth_mm"] is not None:
                for module in modules:
                    if module.type != "corner":
                        module.depth = round(dimensions["depth_mm"])
            if not modules:
                unresolved.append("carcass_boundaries")
            total_module_width = sum(int(module.width or 0) for module in modules)
            if (
                dimensions["width_mm"]
                and not row_width_map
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

    if (scaling and scaling.get("unresolved_zones")) or (
        unresolved and not modules
    ):
        status = "needs_dimensions"
    else:
        status = "ready"

    from app.services.recognition_cache import module_to_dict
    from app.services.recognition_handoff import (
        recognition_modules_to_sales_rows,
    )

    module_dicts = [module_to_dict(module) for module in modules]
    sales_rows = recognition_modules_to_sales_rows(module_dicts)
    provenance = _provenance_summary(module_dicts)
    object_drafts = []
    primary_set = set(scaling.get("primary_groups") or [])
    for number, group in enumerate(groups, start=1):
        draft = group.as_draft()
        draft["id"] = f"C{number}"
        is_primary = (number - 1) in primary_set
        draft["projection_status"] = (
            "primary" if is_primary else (
                "secondary" if scaling else "not_scaled"
            )
        )
        if scaling and is_primary:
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
            height = _group_height(
                group,
                {key: round(value) for key, value in row_height_map.items()},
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
        "sales_rows": sales_rows,
        "provenance": provenance,
        "results_are_editable": True,
        "observation_accounting": accounting,
        "boundary_merges": merges,
        "scaling": scaling,
        "unresolved": unresolved,
        "warnings": warnings,
        "raw_observation": raw,
    }
    return result


def _provenance_summary(modules: list[dict[str, Any]]) -> dict[str, Any]:
    """Разделить элементы на распознанные, предложенные и подтверждённые.

    Синтетическая створка витрины не считается прямым успехом модели:
    она попадает в `proposed`, даже если её bounding box получен делением
    recognised-наблюдения.
    """
    summary: dict[str, Any] = {
        "recognized": {"elements": 0, "doors": 0, "drawers": 0, "glass": 0},
        "proposed": {"elements": 0, "doors": 0, "drawers": 0, "glass": 0},
        "confirmed": {"elements": 0, "doors": 0, "drawers": 0, "glass": 0},
        "synthetic": 0,
        "modules": {"recognized": 0, "proposed": 0, "confirmed": 0},
    }
    for module in modules or []:
        origin = str(module.get("origin") or "recognized")
        if origin not in summary["modules"]:
            origin = "recognized"
        summary["modules"][origin] += 1
        for child in module.get("children") or []:
            if not isinstance(child, dict):
                continue
            child_origin = str(child.get("origin") or "recognized")
            if child_origin not in {"recognized", "proposed", "confirmed"}:
                child_origin = "recognized"
            if child.get("synthetic") and child_origin == "recognized":
                child_origin = "proposed"
            bucket = summary[child_origin]
            bucket["elements"] += 1
            kind = str(child.get("kind") or "").lower()
            if kind in {"door", "glass"}:
                bucket["doors"] += 1
            if kind == "glass" or child.get("is_glass"):
                bucket["glass"] += 1
            if kind == "drawer":
                bucket["drawers"] += max(
                    1, int(child.get("drawer_count") or 1)
                )
            if child.get("synthetic"):
                summary["synthetic"] += 1
    return summary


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
