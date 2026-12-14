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
from collections import defaultdict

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


def _contour_points(obj: dict) -> tuple[list[list[float]], str, str | None]:
    """Точки контура в локальной плоскости панели и источник."""
    segments = obj.get("contour_points")
    if isinstance(segments, list) and segments:
        points: list[list[float]] = []
        for segment in segments:
            if not isinstance(segment, (list, tuple)) or len(segment) != 4:
                continue
            x1, y1, x2, y2 = (float(value) for value in segment)
            if not points:
                points.append([x1, y1])
            points.append([x2, y2])
        if len(points) > 2 and _close(points[0][0], points[-1][0]) and _close(points[0][1], points[-1][1]):
            points.pop()
        if len(points) >= 3 and _polygon_area(points) > 0.5:
            return points, "api_contour_points", None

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
            "(contour_points): построить сетку по длинам сторон нельзя"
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
    }
    if priced and (
        priced.get("price_item_id") is not None or priced.get("material_source")
    ):
        payload.update({
            "price_material": priced.get("material"),
            "article": priced.get("price_article"),
            "price_item_id": priced.get("price_item_id"),
            "material_source": priced.get("material_source"),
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
) -> dict:
    """Собрать промежуточный JSON для Blender из дерева БАЗИС."""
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
            "color_rgb": _color(str(material.get("price_material")
                                    or material.get("cad_material") or "")),
        }
        geometry["mesh"] = _panel_mesh(geometry)
        geometry["bounds_mm"] = _span_summary(geometry["mesh"]["vertices"])
        panels.append(geometry)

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
        "factory_systems": factory_systems,
        "profiles": profiles,
        "skipped": skipped,
        "summary": {
            "panels": len(panels),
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
