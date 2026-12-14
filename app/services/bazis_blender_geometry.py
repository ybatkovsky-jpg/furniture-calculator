"""Экспорт реальной геометрии БАЗИС для Blender через промежуточный JSON.

Зачем не габаритные коробки
---------------------------
Прямоугольник по `GabMin/GabMax` теряет контур панели, толщину, поворот и
привязку материала. Здесь панель переносится как:

* реальный контур в локальной плоскости панели (точки из `Contour.Objects`;
  для прямоугольных панелей без выгруженных точек — точный прямоугольник по
  `ContourWidth/ContourHeight`, а не габарит всего модуля);
* толщина;
* пространственное положение и ориентация: начало и три локальные оси в
  глобальной системе координат (`Object3.ToGlobal`), либо, если шлюз выгрузил
  только `GabMin/GabMax`, ориентация восстанавливается по перестановке
  размеров габарита и помечается как вычисленная;
* материал CAD и сопоставленная позиция прайса (артикул, ID).

Заводские системы ящиков и профили в сетки панелей не попадают: это не
листовые детали. Неизвестная ориентация не маскируется — она остаётся
`unresolved`, чтобы Blender-скрипт мог отказаться строить такую панель.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict

from app.services.bazis_kitchen_layout import apply_kitchen_layout
from app.services.bazis_tree_import import tree_to_spec

SCHEMA_VERSION = "bazis-blender-geometry-1.0"


def _round(value: float) -> float:
    return round(float(value), 4)


def _close(a: float, b: float, tolerance: float = 0.01) -> bool:
    return abs(float(a) - float(b)) <= tolerance


def _polygon_area(points: list[list[float]]) -> float:
    if len(points) < 3:
        return 0.0
    area = 0.0
    for index, point in enumerate(points):
        nxt = points[(index + 1) % len(points)]
        area += point[0] * nxt[1] - nxt[0] * point[1]
    return abs(area) / 2.0


def _distance(a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def _arc_points(element: dict, tolerance: float = 0.05) -> list[list[float]]:
    """Разбить дугу БАЗИС на точки, сохранив направление и радиус."""
    try:
        p1 = [float(element["p1"][0]), float(element["p1"][1])]
        p2 = [float(element["p2"][0]), float(element["p2"][1])]
        center = [float(element["center"][0]), float(element["center"][1])]
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ValueError("неполные данные дуги") from exc
    radius1 = _distance(center, p1)
    radius2 = _distance(center, p2)
    if radius1 <= tolerance or radius2 <= tolerance:
        raise ValueError("нулевой радиус дуги")
    if abs(radius1 - radius2) > max(tolerance, radius1 * 0.002):
        raise ValueError(
            f"радиусы дуги не совпадают: {radius1:.3f} и {radius2:.3f} мм"
        )
    angle1 = math.atan2(p1[1] - center[1], p1[0] - center[0])
    angle2 = math.atan2(p2[1] - center[1], p2[0] - center[0])
    counterclockwise = bool(element.get("dir", True))
    if counterclockwise:
        sweep = (angle2 - angle1) % (2 * math.pi)
        if sweep < 1e-9:
            sweep = 2 * math.pi
    else:
        sweep = -((angle1 - angle2) % (2 * math.pi))
        if abs(sweep) < 1e-9:
            sweep = -2 * math.pi
    steps = max(4, min(256, math.ceil(abs(sweep) / math.radians(5))))
    points = [
        [
            center[0] + radius1 * math.cos(angle1 + sweep * index / steps),
            center[1] + radius1 * math.sin(angle1 + sweep * index / steps),
        ]
        for index in range(steps + 1)
    ]
    points[0] = p1
    points[-1] = p2
    return points


def _assemble_loop(
    segments: list[tuple[float, float, float, float]],
    tolerance: float = 0.05,
) -> tuple[list[list[float]], str | None]:
    """Собрать ровно один замкнутый контур; разрывы не склеивать.

    Элементы контура БАЗИС приходят не обязательно в порядке обхода и с
    произвольным направлением. Здесь они соединяются по совпадению концов:
    если цепочка не сходится, ветвится или образует несколько контуров —
    это ошибка, а не молчаливая склейка.
    """
    if not segments:
        return [], "контур не содержит сегментов"
    remaining = list(segments)
    x1, y1, x2, y2 = remaining.pop(0)
    if _distance((x1, y1), (x2, y2)) <= tolerance:
        return [], "нулевой сегмент контура"
    start: tuple[float, float] = (x1, y1)
    current: tuple[float, float] = (x2, y2)
    loop: list[list[float]] = [[x1, y1], [x2, y2]]
    while remaining:
        matches: list[tuple[int, tuple[float, float]]] = []
        for index, (ax, ay, bx, by) in enumerate(remaining):
            if _distance(current, (ax, ay)) <= tolerance:
                matches.append((index, (bx, by)))
            elif _distance(current, (bx, by)) <= tolerance:
                matches.append((index, (ax, ay)))
        if not matches:
            return [], (
                f"разрыв контура: конец {current[0]:.3f},{current[1]:.3f} "
                "не соединён со следующим сегментом"
            )
        if len(matches) > 1:
            return [], (
                "неоднозначное соединение контура (ветвление или несколько "
                f"контуров) в точке {current[0]:.3f},{current[1]:.3f}"
            )
        index, nxt = matches[0]
        remaining.pop(index)
        loop.append([nxt[0], nxt[1]])
        current = nxt
        if _distance(current, start) <= tolerance and remaining:
            return [], "контур замкнулся раньше конца списка (несколько контуров)"
    if _distance(current, start) > tolerance:
        return [], (
            f"контур не замкнут: конец {current[0]:.3f},{current[1]:.3f}, "
            f"начало {start[0]:.3f},{start[1]:.3f}"
        )
    if len(loop) > 1 and _close(loop[0][0], loop[-1][0]) and _close(loop[0][1], loop[-1][1]):
        loop.pop()
    if len(loop) < 3 or _polygon_area(loop) <= 0.5:
        return [], "контур вырожден (меньше трёх точек или нулевая площадь)"
    return loop, None


def _contour_points(obj: dict) -> tuple[list[list[float]], str, str | None]:
    """Точки контура в локальной плоскости панели и источник."""
    elements = obj.get("contour_elements")
    if isinstance(elements, list) and elements:
        segments: list[tuple[float, float, float, float]] = []
        for element in elements:
            if not isinstance(element, dict):
                return [], "broken_or_unsupported", "некорректная запись элемента контура"
            kind = str(element.get("type") or "")
            if kind == "line":
                try:
                    segments.append((
                        float(element["p1"][0]), float(element["p1"][1]),
                        float(element["p2"][0]), float(element["p2"][1]),
                    ))
                except (KeyError, TypeError, ValueError, IndexError):
                    return [], "broken_or_unsupported", "у линейного элемента нет точек"
            elif kind == "arc":
                try:
                    arc = _arc_points(element)
                except ValueError as exc:
                    return [], "broken_or_unsupported", f"дуга не перенесена: {exc}"
                for index in range(len(arc) - 1):
                    segments.append((arc[index][0], arc[index][1],
                                     arc[index + 1][0], arc[index + 1][1]))
            else:
                return [], "broken_or_unsupported", (
                    f"элемент контура типа «{element.get('eltype') or kind or '?'}» "
                    "не поддержан: потеря дуги/окружности недопустима"
                )
        loop, error = _assemble_loop(segments)
        if error:
            return [], "broken_or_unsupported", error
        return loop, "api_contour_elements", None

    segments = obj.get("contour_points")
    if isinstance(segments, list) and segments:
        parsed: list[tuple[float, float, float, float]] = []
        for segment in segments:
            if not isinstance(segment, (list, tuple)) or len(segment) != 4:
                return [], "broken_or_unsupported", "некорректный сегмент контура"
            parsed.append(tuple(float(value) for value in segment))
        loop, error = _assemble_loop(parsed)
        if error:
            return [], "broken_or_unsupported", error
        return loop, "api_contour_points", None

    contour = obj.get("contour")
    widths = obj.get("w")
    heights = obj.get("h")
    if (isinstance(contour, list) and len(contour) == 4
            and all(isinstance(edge, dict) and edge.get("len") is not None for edge in contour)
            and widths and heights):
        # Для прямоугольной панели длины сторон однозначно задают контур;
        # это реальный контур детали, а не габаритная коробка модуля.
        points = [[0.0, 0.0], [float(widths), 0.0],
                  [float(widths), float(heights)], [0.0, float(heights)]]
        return points, "rectangle_from_contour_sides", None

    if isinstance(contour, list) and len(contour) >= 3:
        return [], "unavailable", (
            "контур не прямоугольный, а шлюз не выгрузил точки "
            "(contour_elements/contour_points): построить сетку по длинам сторон нельзя"
        )
    return [], "unavailable", "контур панели не выгружен"


def _axes_from_bounds(obj: dict, width: float, height: float, thickness: float) -> dict | None:
    """Восстановить ориентацию по перестановке размеров габарита (если нет ToGlobal)."""
    bounds = obj.get("bounds_mm")
    if not isinstance(bounds, dict):
        return None
    low = bounds.get("min")
    high = bounds.get("max")
    if not (isinstance(low, list) and isinstance(high, list) and len(low) == 3 and len(high) == 3):
        return None
    extents = [float(high[i]) - float(low[i]) for i in range(3)]
    dims = [float(width), float(height), float(thickness)]
    remaining = [0, 1, 2]
    mapping: list[int] = []
    for dim in dims:
        match = next((axis for axis in remaining if _close(extents[axis], dim, 0.6)), None)
        if match is None:
            return None
        remaining.remove(match)
        mapping.append(match)
    axes = []
    for axis in mapping:
        vector = [0.0, 0.0, 0.0]
        vector[axis] = 1.0
        axes.append(vector)
    return {
        "origin": [float(low[0]), float(low[1]), float(low[2])],
        "x": axes[0], "y": axes[1], "z": axes[2],
        "orientation_source": "bounds_dimension_permutation",
        "orientation_confidence": "inferred",
    }


def _transform(obj: dict, width: float, height: float, thickness: float) -> dict:
    transform = obj.get("transform")
    if isinstance(transform, dict):
        try:
            origin = [float(value) for value in transform["origin"]]
            x_axis = [float(value) for value in transform["x"]]
            y_axis = [float(value) for value in transform["y"]]
            z_axis = [float(value) for value in transform["z"]]
            if all(len(vector) == 3 for vector in (origin, x_axis, y_axis, z_axis)):
                return {
                    "origin": origin, "x": x_axis, "y": y_axis, "z": z_axis,
                    "orientation_source": "api_ToGlobal",
                    "orientation_confidence": "verified_by_cad_api",
                }
        except (KeyError, TypeError, ValueError):
            pass
    inferred = _axes_from_bounds(obj, width, height, thickness)
    if inferred is not None:
        return inferred
    return {
        "origin": [float(obj.get("gx") or 0), float(obj.get("gy") or 0),
                   float(obj.get("gz") or 0)],
        "x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0], "z": [0.0, 0.0, 1.0],
        "orientation_source": "unresolved_default",
        "orientation_confidence": "unresolved",
    }


def _material_payload(obj: dict, priced: dict | None) -> dict:
    cad = str(obj.get("material") or "")
    payload = {
        "cad_material": cad.replace("\r", " / ").strip(),
        "price_material": None,
        "article": None,
        "price_item_id": None,
        "material_source": None,
        "decor_code": None,
        "thickness_status": None,
    }
    variant = obj.get("variant_material")
    if isinstance(variant, dict) and variant.get("name"):
        payload.update({
            "price_material": variant.get("name"),
            "article": variant.get("article"),
            "price_item_id": variant.get("item_id"),
            "material_source": "variant_construction",
            "decor_code": variant.get("decor_code"),
            "thickness_status": variant.get("thickness_status"),
        })
        return payload
    if priced and (
        priced.get("price_item_id") is not None or priced.get("material_source")
    ):
        payload.update({
            "price_material": priced.get("material"),
            "article": priced.get("price_article"),
            "price_item_id": priced.get("price_item_id"),
            "material_source": priced.get("material_source"),
            "decor_code": priced.get("decor_code"),
            "thickness_status": priced.get("thickness_status"),
        })
    return payload


def _panel_mesh(panel: dict) -> dict:
    """Вершины и грани панели в мировых координатах (мм)."""
    points = panel["contour"]
    thickness = float(panel["thickness_mm"])
    transform = panel["transform"]
    origin = transform["origin"]
    x_axis = transform["x"]
    y_axis = transform["y"]
    z_axis = transform["z"]
    count = len(points)
    vertices: list[list[float]] = []
    for depth in (0.0, thickness):
        for x, y in points:
            vertices.append([
                _round(origin[i] + x_axis[i] * x + y_axis[i] * y + z_axis[i] * depth)
                for i in range(3)
            ])
    faces: list[list[int]] = []
    faces.append(list(range(count - 1, -1, -1)))
    faces.append(list(range(count, count * 2)))
    for index in range(count):
        nxt = (index + 1) % count
        faces.append([index, nxt, nxt + count, index + count])
    return {"vertices": vertices, "faces": faces,
            "vertices_count": len(vertices), "faces_count": len(faces)}


def _span_summary(vertices: list[list[float]]) -> dict:
    if not vertices:
        return {}
    low = [min(vertex[i] for vertex in vertices) for i in range(3)]
    high = [max(vertex[i] for vertex in vertices) for i in range(3)]
    return {"min": [_round(value) for value in low],
            "max": [_round(value) for value in high],
            "size": [_round(high[i] - low[i]) for i in range(3)]}


def _color(name: str) -> list[float]:
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return [round(0.25 + digest[i] / 255 * 0.5, 3) for i in range(3)]


def _panel_key(name, width, height, thickness, material, gx, gy, gz) -> tuple:
    def num(value):
        try:
            return round(float(value), 2)
        except (TypeError, ValueError):
            return None

    return (
        str(name or ""),
        num(width), num(height), num(thickness),
        str(material or ""), num(gx), num(gy), num(gz),
    )


def _merge_panel_records(tree: dict) -> list[dict]:
    """Подмешать данные `Model.forEachPanel` (GabMax, ToGlobal, контур).

    Дерево объектов (`walkNode`) и список `panels` приходят из разных обходов
    API. Сопоставление — по имени, размерам, материалу и GabMin, без
    угадывания; лишние записи остаются неиспользованными.
    """
    records: dict[tuple, list[dict]] = defaultdict(list)
    basic_records: dict[tuple, list[dict]] = defaultdict(list)
    used: set[int] = set()

    def take(mapping: dict[tuple, list[dict]], key: tuple) -> dict | None:
        for record in mapping.get(key, []):
            if id(record) not in used:
                used.add(id(record))
                return record
        return None

    for record in tree.get("panels") or []:
        key = _panel_key(
            record.get("name"), record.get("w"), record.get("h"), record.get("t"),
            record.get("material"), record.get("gx"), record.get("gy"), record.get("gz"),
        )
        records[key].append(record)
        basic_key = _panel_key(
            record.get("name"), record.get("w"), record.get("h"), record.get("t"),
            record.get("material"), None, None, None,
        )
        basic_records[basic_key].append(record)
    merged: list[dict] = []
    for obj in tree.get("objects") or []:
        copy = dict(obj)
        key = _panel_key(
            obj.get("name"), obj.get("w"), obj.get("h"), obj.get("thickness"),
            obj.get("material"), obj.get("gx"), obj.get("gy"), obj.get("gz"),
        )
        record = take(records, key)
        if record is None:
            # Старый снимок дерева не содержал GabMin у объектов: порядок
            # `walkNode` и `Model.forEachPanel` совпадает, поэтому берём
            # оставшуюся запись с теми же именем/размерами/материалом.
            basic_key = _panel_key(
                obj.get("name"), obj.get("w"), obj.get("h"), obj.get("thickness"),
                obj.get("material"), None, None, None,
            )
            record = take(basic_records, basic_key)
        if record is not None:
            if isinstance(record.get("transform"), dict):
                copy["transform"] = record["transform"]
            if isinstance(record.get("contour_points"), list) and record["contour_points"]:
                copy["contour_points"] = record["contour_points"]
            if all(record.get(axis) is not None for axis in ("gx2", "gy2", "gz2")):
                copy["bounds_mm"] = {
                    "min": [record.get("gx"), record.get("gy"), record.get("gz")],
                    "max": [record.get("gx2"), record.get("gy2"), record.get("gz2")],
                }
        merged.append(copy)
    return merged


def build_blender_geometry(
    tree: dict,
    *,
    priced_spec=None,
    prices_meta: dict | None = None,
    layout: str | None = None,
) -> dict:
    """Собрать промежуточный JSON для Blender из дерева БАЗИС."""
    if layout == "kitchen":
        tree = apply_kitchen_layout(tree)
    spec = priced_spec if priced_spec is not None else tree_to_spec(tree)
    product = spec.products[0] if spec.products else {}
    priced_by_path = {
        str(panel.get("source_path") or panel.get("source_index")): panel
        for panel in product.get("panels", [])
    }
    inventory = product.get("object_inventory") or []
    objects = _merge_panel_records(tree)
    assignments_by_ref = {
        str(item.get("source_ref")): item
        for item in (prices_meta or {}).get("assignments", [])
        if item.get("kind") == "panel"
    }
    panels: list[dict] = []
    skipped: list[dict] = []
    factory_systems: list[dict] = []
    profiles: list[dict] = []
    hardware_proxies: list[dict] = []

    for row in inventory:
        classification = str(row.get("classification") or "")
        source = row.get("source") if isinstance(row.get("source"), dict) else {}
        if classification == "drawer_system_candidate":
            factory_systems.append({
                "path": source.get("path"), "name": source.get("name"),
                "nominal_width_mm": row.get("nominal_width_mm"),
                "height_mm": row.get("height_mm"),
                "resizable": False,
                "reason": "factory system: select by standard width, never stretch",
            })
        elif classification == "profile_candidate":
            profiles.append({"path": source.get("path"), "name": source.get("name"),
                             "material": source.get("material")})

    for panel in product.get("panels", []):
        index = panel.get("source_index")
        path = panel.get("source_path")
        obj = objects[index] if isinstance(index, int) and 0 <= index < len(objects) else None
        if obj is None and path:
            obj = next((item for item in objects if item.get("path") == path), None)
        if obj is None:
            skipped.append({"path": path, "reason": "исходный объект дерева не найден"})
            continue
        width = float(panel.get("length_mm") or obj.get("w") or 0)
        height = float(panel.get("width_mm") or obj.get("h") or 0)
        thickness = float(panel.get("thickness_mm") or obj.get("thickness") or 0)
        contour, contour_source, contour_warning = _contour_points(obj)
        transform = _transform(obj, width, height, thickness)
        if not contour:
            skipped.append({
                "path": path, "name": obj.get("name"),
                "classification": "panel_candidate",
                "reason": contour_warning or "контур не выгружен",
            })
            continue
        if transform["orientation_confidence"] == "unresolved":
            skipped.append({
                "path": path, "name": obj.get("name"),
                "classification": "panel_candidate",
                "reason": (
                    "ориентация панели не выгружена (нужны ToGlobal или GabMax): "
                    "сетка не строится, чтобы не подменить плоскость панели"
                ),
            })
            continue
        priced = priced_by_path.get(str(path or index))
        material = _material_payload(obj, priced)
        assignment = assignments_by_ref.get(str(path))
        if assignment and not material.get("price_material"):
            material.update({
                "price_material": assignment.get("name"),
                "article": assignment.get("article"),
                "price_item_id": assignment.get("price_item_id"),
                "material_source": assignment.get("assignment"),
            })
        edge_material_rows = []
        contour_lengths = [
            float(side.get("len")) if isinstance(side, dict)
            and isinstance(side.get("len"), (int, float)) else None
            for side in (obj.get("contour") or [])
        ]
        for butt in obj.get("butts") or []:
            if not isinstance(butt, dict):
                continue
            annotation = butt.get("variant_edge")
            if not isinstance(annotation, dict):
                continue
            if annotation.get("status") not in ("tier_article", "compatible_article"):
                continue
            edge_material_rows.append({
                "side": butt.get("elem"),
                "length_mm": (
                    contour_lengths[butt.get("elem")]
                    if isinstance(butt.get("elem"), int)
                    and 0 <= butt.get("elem") < len(contour_lengths)
                    else None
                ),
                "cad_material": str(butt.get("material") or "").replace("\r", " / ").strip(),
                "price_material": annotation.get("name"),
                "article": annotation.get("article"),
                "price_item_id": annotation.get("item_id"),
                "material_source": "variant_construction",
                "width_mm": annotation.get("width_mm"),
                "thickness_mm": annotation.get("thickness_mm"),
            })
        geometry = {
            "id": f"panel-{path or index}",
            "path": path,
            "name": str(obj.get("name") or ""),
            "contour": contour,
            "contour_source": contour_source,
            "thickness_mm": thickness,
            "width_mm": width,
            "height_mm": height,
            "transform": transform,
            "material": material,
            "edges": edge_material_rows,
            "decorative_context": bool(obj.get("decorative_context")),
            "context_note": obj.get("context_note"),
            "color_rgb": _color(str(material.get("price_material")
                                    or material.get("cad_material") or "")),
        }
        geometry["mesh"] = _panel_mesh(geometry)
        geometry["bounds_mm"] = _span_summary(geometry["mesh"]["vertices"])
        panels.append(geometry)

    for obj in objects:
        bounds = obj.get("bounds_mm")
        if not isinstance(bounds, dict) or obj.get("count"):
            continue
        if (obj.get("thickness") or 0) > 0:
            continue
        name = str(obj.get("name") or "")
        folded = name.casefold()
        if "ручка" in folded:
            kind = "handle"
        elif "чашка петли" in folded:
            kind = "hinge"
        else:
            continue
        hardware_proxies.append({
            "id": f"hw-{obj.get('path')}",
            "path": obj.get("path"),
            "kind": kind,
            "name": name,
            "bounds_mm": bounds,
            "material": "metal",
            "article": (
                (obj.get("variant_hardware") or {}).get("article")
                if isinstance(obj.get("variant_hardware"), dict) else None
            ),
            "price_material": (
                (obj.get("variant_hardware") or {}).get("name")
                if isinstance(obj.get("variant_hardware"), dict) else None
            ),
            "price_item_id": (
                (obj.get("variant_hardware") or {}).get("item_id")
                if isinstance(obj.get("variant_hardware"), dict) else None
            ),
            "material_source": (
                "variant_construction"
                if isinstance(obj.get("variant_hardware"), dict) else None
            ),
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "units": "mm",
        "source": {
            "tree_job": tree.get("job_id"),
            "tree_objects": len(objects),
            "spec_warnings": len(getattr(spec, "warnings", []) or []),
        },
        "prices": prices_meta or {},
        "panels": panels,
        "hardware_proxies": hardware_proxies,
        "factory_systems": factory_systems,
        "profiles": profiles,
        "skipped": skipped,
        "summary": {
            "panels": len(panels),
            "hardware_proxies": len(hardware_proxies),
            "factory_systems": len(factory_systems),
            "profiles": len(profiles),
            "skipped": len(skipped),
            "orientation_sources": _counts(
                panel["transform"]["orientation_source"] for panel in panels
            ),
            "contour_sources": _counts(panel["contour_source"] for panel in panels),
        },
    }


def _counts(values) -> dict[str, int]:
    result: dict[str, int] = defaultdict(int)
    for value in values:
        result[str(value)] += 1
    return dict(result)


def export_blender_json(tree: dict, path, *, priced_spec=None, prices_meta=None) -> dict:
    """Записать JSON и вернуть его содержимое."""
    from pathlib import Path

    payload = build_blender_geometry(
        tree, priced_spec=priced_spec, prices_meta=prices_meta
    )
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return payload


def cad_to_blender_mm(point) -> tuple[float, float, float]:
    """БАЗИС (Y вверх, +Z фронт) → Blender (Z вверх, -Y фронт)."""
    x, y, z = point
    return (float(x), -float(z), float(y))


def validate_geometry_against_tree(payload: dict, tree: dict) -> list[str]:
    """Сверить мировой габарит каждой сетки с исходной геометрией БАЗИС.

    Сетка в JSON — в координатах БАЗИС (мм); проверяется и она, и габарит
    после перехода в систему Blender `(x, -z, y)`. Допуск 0,6 мм учитывает
    округление точек контура и разбиение дуг.
    """
    errors: list[str] = []
    source = {
        str(obj.get("path")): obj
        for obj in _merge_panel_records(tree)
        if isinstance(obj.get("bounds_mm"), dict)
    }
    for panel in payload.get("panels") or []:
        path = str(panel.get("path"))
        obj = source.get(path)
        if obj is None:
            errors.append(f"{path}: исходный объект дерева не найден")
            continue
        source_bounds = obj["bounds_mm"]
        mesh_bounds = panel.get("bounds_mm") or {}
        try:
            for index in range(3):
                if abs(float(mesh_bounds["min"][index]) - float(source_bounds["min"][index])) > 0.6:
                    errors.append(f"{path}: min[{index}] не совпадает с БАЗИС")
                if abs(float(mesh_bounds["max"][index]) - float(source_bounds["max"][index])) > 0.6:
                    errors.append(f"{path}: max[{index}] не совпадает с БАЗИС")
        except (KeyError, TypeError, ValueError, IndexError):
            errors.append(f"{path}: нет габарита сетки или источника")
            continue
        try:
            expected_min = cad_to_blender_mm([
                source_bounds["min"][0], source_bounds["min"][1], source_bounds["max"][2]
            ])
            expected_max = cad_to_blender_mm([
                source_bounds["max"][0], source_bounds["max"][1], source_bounds["min"][2]
            ])
            blender_min = cad_to_blender_mm([
                mesh_bounds["min"][0], mesh_bounds["min"][1], mesh_bounds["max"][2]
            ])
            blender_max = cad_to_blender_mm([
                mesh_bounds["max"][0], mesh_bounds["max"][1], mesh_bounds["min"][2]
            ])
            for index in range(3):
                if abs(blender_min[index] - expected_min[index]) > 0.6:
                    errors.append(f"{path}: габарит Blender min[{index}] не совпадает")
                if abs(blender_max[index] - expected_max[index]) > 0.6:
                    errors.append(f"{path}: габарит Blender max[{index}] не совпадает")
        except (KeyError, TypeError, ValueError, IndexError):
            errors.append(f"{path}: не удалось проверить габарит Blender")
    return errors
