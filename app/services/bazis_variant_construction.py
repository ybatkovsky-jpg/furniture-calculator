"""Отдельная CAD-конструкция (JSON-вариант) для каждой комплектации.

ВАЖНОЕ ОГРАНИЧЕНИЕ: Script API БАЗИС (2022.12.21.36090) не имеет
проверенной операции замены материала/толщины панели и фурнитуры в готовом
B3D. Поэтому вариант строится как производная CAD-модель: панели текущей
модели получают выбранный артикул, толщину фасада и кромку, а фурнитура и
заводские системы пересчитываются по текущему дереву. Это не выдача
варианта за нативный B3D.

Если меняется толщина фасада, геометрия фасадной панели перестраивается
(толщина растёт от задней плоскости), остальные панели и их контуры не
меняются. Петли считаются по фактическим створкам текущей модели:
<=900 мм — 2, <=1200 мм — 3, иначе 4 на створку. Кромка получает
совместимый артикул; 43-мм кромка без цены остаётся неподтверждённой.
Заводская система ящиков не растягивается: она остаётся отдельным
объектом, а её подбор по ширине фиксируется как blocked/unverified.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from app.services.bazis_hardware_compat import evaluate_hinge_compatibility
from app.services.bazis_procurement import select_drawer_system
from app.services.bazis_tier_estimate import _edge_code, panel_role, select_tier
from app.services.bazis_tree_import import tree_to_spec
from app.services.variant_catalog import load_catalog

SCHEMA_VERSION = "bazis-variant-construction-1.0"


def hinge_count_for_door(height_mm: float) -> int:
    if height_mm <= 900:
        return 2
    if height_mm <= 1200:
        return 3
    return 4


def _is_door(name: str) -> bool:
    text = str(name or "").casefold()
    if "цокол" in text or "фасад ящика" in text:
        return False
    return "дверь" in text or "барная" in text


def _axes(obj: dict) -> tuple[list[float], list[float], list[float], list[float]] | None:
    transform = obj.get("transform")
    if not isinstance(transform, dict):
        return None
    try:
        return (
            [float(v) for v in transform["origin"]],
            [float(v) for v in transform["x"]],
            [float(v) for v in transform["y"]],
            [float(v) for v in transform["z"]],
        )
    except (KeyError, TypeError, ValueError):
        return None


def _box_bounds(obj: dict, thickess_mm: float) -> dict | None:
    axes = _axes(obj)
    if axes is None:
        return None
    origin, x_axis, y_axis, z_axis = axes
    width = float(obj.get("w") or 0)
    height = float(obj.get("h") or 0)
    points = []
    for sx in (0.0, width):
        for sy in (0.0, height):
            for sz in (0.0, thickess_mm):
                points.append([
                    origin[i] + x_axis[i] * sx + y_axis[i] * sy + z_axis[i] * sz
                    for i in range(3)
                ])
    return {
        "min": [round(min(point[i] for point in points), 4) for i in range(3)],
        "max": [round(max(point[i] for point in points), 4) for i in range(3)],
    }


def _edge_choice(catalog: dict[str, list[dict]], tier_selection, width: float, thickness: float):
    entry = tier_selection.entry if tier_selection else None
    if entry is not None:
        entry_thickness, entry_width = entry.edge_size_mm
        if entry_thickness is None:
            entry_thickness = entry.thickness_mm
        if (entry_width is not None and entry_thickness is not None
                and abs(entry_width - width) <= 0.01
                and abs(entry_thickness - thickness) <= 0.01):
            return entry.name, entry.article, entry.id, "tier_article", None
    compatible = []
    for row in catalog.get("edge", []):
        edge = row.get("edge_size_mm") or [row.get("thickness_mm"), None]
        edge_thickness = edge[0] if edge else row.get("thickness_mm")
        edge_width = edge[1] if len(edge) > 1 else None
        if (edge_width is not None and edge_thickness is not None
                and abs(float(edge_width) - width) <= 0.01
                and abs(float(edge_thickness) - thickness) <= 0.01):
            compatible.append(row)
    if compatible:
        chosen = min(
            compatible,
            key=lambda row: (float(row.get("unit_price") or 0), str(row.get("name"))),
        )
        return (
            chosen.get("name"), chosen.get("article"), chosen.get("id"),
            "compatible_article",
            (
                f"артикул уровня {entry.article if entry else '—'} несовместим с "
                f"{width:g}×{thickness:g} мм; выбран совместимый"
            ),
        )
    # Несовместимый артикул не переносим даже как «предварительный»:
    # иначе он попадёт в отчёт как выбранный, хотя цена не применялась.
    return "—", None, None, "unresolved", (
        f"нет совместимой кромки {width:g}×{thickness:g} мм"
    )


def _handle_count(tree: dict) -> int:
    count = 0
    for obj in tree.get("objects") or []:
        name = str(obj.get("name") or "")
        if obj.get("count") or (obj.get("thickness") or 0) > 0 or not obj.get("bounds_mm"):
            continue
        if name.split("\r")[0].strip().casefold() == "ручка-скоба 96мм":
            count += 1
    return count


def _hinge_leaf_count(tree: dict) -> int:
    count = 0
    for obj in tree.get("objects") or []:
        name = str(obj.get("name") or "")
        if obj.get("count") or (obj.get("thickness") or 0) > 0 or not obj.get("bounds_mm"):
            continue
        if name.split("\r")[0].strip().casefold().endswith("чашка петли"):
            count += 1
    return count


def _facade_gaps(tree: dict, tolerance: float = 20.0) -> list[dict]:
    """Зазоры между соседними фасадами в одной плоскости (по текущей модели)."""
    objects = [
        obj for obj in tree.get("objects") or []
        if panel_role(
            str(obj.get("material") or ""), obj.get("thickness"),
            str(obj.get("name") or ""),
        ) == "facades"
        and obj.get("bounds_mm")
        and "цокол" not in str(obj.get("name") or "").casefold()
    ]
    gaps = []
    for index, first in enumerate(objects):
        first_axes = _axes(first)
        if first_axes is None:
            continue
        origin, _x_axis, _y_axis, z_axis = first_axes
        for second in objects[index + 1:]:
            second_axes = _axes(second)
            if second_axes is None:
                continue
            origin2, _x2, _y2, z2 = second_axes
            # Одна плоскость: нормали параллельны и расстояние по нормали ~0.
            if any(abs(z_axis[i] - z2[i]) > 0.01 for i in range(3)):
                continue
            delta = [origin2[i] - origin[i] for i in range(3)]
            normal_distance = sum(delta[i] * z_axis[i] for i in range(3))
            if abs(normal_distance) > 0.6:
                continue
            # Проекции на две оси первой панели.
            def projection(obj, axes, axis_index):
                o, ax, ay, _az = axes
                width = float(obj.get("w") or 0)
                height = float(obj.get("h") or 0)
                axis = (ax, ay)[axis_index]
                values = []
                for sx in (0.0, width):
                    for sy in (0.0, height):
                        values.append(sum(
                            (o[i] + ax[i] * sx + ay[i] * sy) * axis[i]
                            for i in range(3)
                        ))
                return min(values), max(values)

            first_rect = [projection(first, first_axes, k) for k in (0, 1)]
            second_rect = [projection(second, second_axes, k) for k in (0, 1)]
            for k in (0, 1):
                other = 1 - k
                overlap_start = max(first_rect[other][0], second_rect[other][0])
                overlap_end = min(first_rect[other][1], second_rect[other][1])
                if overlap_end - overlap_start <= 1.0:
                    continue
                gap = max(
                    second_rect[k][0] - first_rect[k][1],
                    first_rect[k][0] - second_rect[k][1],
                )
                if 0.0 <= gap <= tolerance:
                    gaps.append({
                        "first": first.get("path"), "second": second.get("path"),
                        "gap_mm": round(gap, 3), "axis": "x" if k == 0 else "y",
                    })
    return gaps


def build_variant_tree(
    tree: dict,
    tier_key: str,
    catalog: dict[str, list[dict]] | None = None,
    *,
    selections: dict | None = None,
) -> tuple[dict, dict]:
    """Вернуть (вариантное дерево, метаданные конструкции)."""
    catalog = catalog if catalog is not None else load_catalog(None)
    # Подбор материалов выполняется один раз. Если снимок уже содержит
    # зафиксированный выбор, повторный независимый подбор запрещён.
    selections = (
        selections
        if selections is not None
        else select_tier(catalog, tier_key, facade_thickness_mm=None)
    )
    variant = copy.deepcopy(tree)
    # Старые записи Model.forEachPanel больше не соответствуют изменённой
    # геометрии; дерево объектов содержит transform/contours/bounds.
    variant["panels"] = []
    issues: list[str] = []
    facade_entry = selections["facades"].entry
    ldsp_entry = selections["ldsp"].entry
    edge_selection = selections["edge"]
    hinge_entry = selections["hinges"].entry
    handle_entry = selections["handles"].entry
    drawer_entry = selections["drawers"].entry
    facade_thickness = facade_entry.thickness_mm if facade_entry else None

    edge_totals: dict[tuple, dict] = {}
    door_rows: list[dict] = []
    hinge_checks: list[dict] = []
    hinge_total = 0
    # Привязка фурнитуры к артикулу фиксируется в самом дереве, чтобы
    # геометрия/рендер и закупка читали один и тот же выбор. Это делается
    # отдельным проходом: у фурнитуры нет w/h/thickness, поэтому основной
    # цикл панелей её пропускает.
    for obj in variant.get("objects") or []:
        folded_name = (
            str(obj.get("name") or "").split("\r")[0].strip().casefold()
        )
        if (
            obj.get("count")
            or (obj.get("thickness") or 0) > 0
            or not obj.get("bounds_mm")
        ):
            continue
        if folded_name.endswith("чашка петли") and hinge_entry is not None:
            obj["variant_hardware"] = {
                "kind": "hinges", "article": hinge_entry.article,
                "name": hinge_entry.name, "item_id": hinge_entry.id,
            }
        elif folded_name == "ручка-скоба 96мм" and handle_entry is not None:
            obj["variant_hardware"] = {
                "kind": "handles", "article": handle_entry.article,
                "name": handle_entry.name, "item_id": handle_entry.id,
            }
    for obj in variant.get("objects") or []:
        if obj.get("w") is None or obj.get("h") is None or obj.get("thickness") is None:
            continue
        role = panel_role(
            str(obj.get("material") or ""), obj.get("thickness"),
            str(obj.get("name") or ""),
        )
        if role == "facades" and facade_entry is not None:
            if facade_thickness is not None and abs(float(facade_thickness) - float(obj["thickness"])) > 0.01:
                old_thickness = float(obj["thickness"])
                delta = float(facade_thickness) - old_thickness
                obj["thickness"] = float(facade_thickness)
                # Толщина растёт от задней плоскости вдоль локальной оси Z.
                axes = _axes(obj)
                bounds = obj.get("bounds_mm")
                if axes is not None and isinstance(bounds, dict):
                    z_axis = axes[3]
                    for index in range(3):
                        shift = z_axis[index] * delta
                        if shift >= 0:
                            bounds["max"][index] = round(
                                float(bounds["max"][index]) + shift, 4
                            )
                        else:
                            bounds["min"][index] = round(
                                float(bounds["min"][index]) + shift, 4
                            )
            obj["variant_material"] = {
                "name": facade_entry.name, "article": facade_entry.article,
                "item_id": facade_entry.id, "thickness_mm": facade_thickness,
            }
        elif role == "ldsp" and ldsp_entry is not None:
            obj["variant_material"] = {
                "name": ldsp_entry.name, "article": ldsp_entry.article,
                "item_id": ldsp_entry.id, "thickness_mm": obj["thickness"],
                "thickness_status": "cad_thickness",
            }
        elif role == "facades":
            issues.append(f"{obj.get('path')}: фасад не выбран")
        if role == "facades" and facade_entry is not None:
            # Для Blender-геометрии материал фасада — выбранный артикул.
            obj["material"] = facade_entry.name

        if role == "facades" and _is_door(str(obj.get("name") or "")):
            hinges = hinge_count_for_door(float(obj.get("h") or 0))
            hinge_total += hinges
            door_rows.append({
                "path": obj.get("path"), "name": obj.get("name"),
                "height_mm": round(float(obj.get("h") or 0), 1),
                "hinges_per_door": hinges,
                "hinge_article": hinge_entry.article if hinge_entry else None,
                "hinge_name": hinge_entry.name if hinge_entry else None,
            })
            if hinge_entry is not None:
                check = evaluate_hinge_compatibility(
                    obj, hinge_entry, facade_entry=facade_entry,
                    hinge_count=hinges,
                )
                check["path"] = obj.get("path")
                check["door_name"] = obj.get("name")
                door_rows[-1]["compatibility"] = check
                hinge_checks.append(check)
                if check["status"] != "verified":
                    detail = ", ".join(
                        check["reasons"] + check["missing"]
                    )
                    issues.append(
                        f"{obj.get('path')}: петля "
                        f"{hinge_entry.article} — совместимость "
                        f"{check['status']}"
                        + (f": {detail}" if detail else "")
                    )

        if role in ("ldsp", "facades") and obj.get("butts"):
            for butt in obj.get("butts") or []:
                if not isinstance(butt, dict):
                    continue
                edge_name = str(butt.get("material") or "")
                width = butt.get("width")
                thickness_e = butt.get("thickness")
                if not (isinstance(width, (int, float)) and width > 0):
                    width = None
                if not (isinstance(thickness_e, (int, float)) and thickness_e > 0):
                    thickness_e = None
                parsed_thickness, parsed_width = _edge_code(edge_name)
                if width is None:
                    width = parsed_width
                if thickness_e is None:
                    thickness_e = parsed_thickness
                if width is None or thickness_e is None:
                    butt["variant_edge"] = {
                        "article": None, "name": None, "item_id": None,
                        "status": "unresolved",
                        "note": "размер кромки не подтверждён",
                    }
                    continue
                name, article, item_id, status, note = _edge_choice(
                    catalog, edge_selection, float(width), float(thickness_e)
                )
                butt["variant_edge"] = {
                    "article": article, "name": name, "item_id": item_id,
                    "width_mm": float(width), "thickness_mm": float(thickness_e),
                    "status": status, "note": note,
                }
                if status == "unresolved":
                    issues.append(
                        f"{obj.get('path')}: кромка {width:g}×{thickness_e:g} мм "
                        "не сопоставлена"
                    )

    variant_spec = tree_to_spec(variant)
    for panel in variant_spec.products[0].get("panels") or []:
        for edge in panel.get("edges") or []:
            width = edge.get("width_mm")
            thickness = edge.get("thickness_mm")
            if width is None or thickness is None:
                nominal = edge.get("nominal_from_code") or {}
                width = width if width is not None else nominal.get("width_mm")
                thickness = thickness if thickness is not None else nominal.get("thickness_mm")
            if width is None or thickness is None:
                continue
            annotation = edge.get("variant_edge") or {}
            if annotation.get("status") and annotation.get("item_id") is not None:
                name = annotation.get("name")
                article = annotation.get("article")
                item_id = annotation.get("item_id")
                status = annotation.get("status")
                note = annotation.get("note")
            else:
                name, article, item_id, status, note = _edge_choice(
                    catalog, edge_selection, float(width), float(thickness)
                )
                status = status or "unresolved"
            length = float(edge.get("length_mm") or 0)
            key = (article, float(width), float(thickness), status)
            bucket = edge_totals.setdefault(key, {
                "article": article, "name": name, "item_id": item_id,
                "width_mm": float(width), "thickness_mm": float(thickness),
                "status": status, "length_m": 0.0, "note": note,
            })
            bucket["length_m"] += length / 1000.0
            if status == "unresolved" and not annotation.get("status"):
                issues.append(
                    f"{panel.get('source_path')}: кромка {width:g}×{thickness:g} мм "
                    "не сопоставлена"
                )

    # Петли/ручки считаются по текущей модели, не по старому batch.
    current_hinges = _hinge_leaf_count(tree)
    if current_hinges and current_hinges != hinge_total:
        issues.append(
            f"петли: по створкам {hinge_total}, в исходной модели {current_hinges}"
        )
    handles = _handle_count(tree)
    # Заводские системы: не растягиваем, только фиксируем подбор.
    base_spec = tree_to_spec(tree)
    drawer_systems = []
    for row in (base_spec.products[0].get("object_inventory") or []):
        if row.get("classification") != "drawer_system_candidate":
            continue
        source = row.get("source") if isinstance(row.get("source"), dict) else {}
        system_input = {
            **source,
            "nominal_width_mm": (
                row.get("nominal_width_mm")
                if row.get("nominal_width_mm") is not None
                else source.get("nominal_width_mm")
            ),
            "height_mm": (
                row.get("height_mm")
                if row.get("height_mm") is not None
                else source.get("height_mm")
            ),
            **{
                key: row.get(key)
                for key in (
                    "installation_width_mm", "installation_height_mm",
                    "installation_depth_mm",
                )
                if row.get(key) is not None
            },
        }
        selected, reason, candidates = select_drawer_system(
            system_input, catalog.get("drawers", []),
            preferred=drawer_entry.as_dict() if drawer_entry else None,
        )
        drawer_systems.append({
            "path": source.get("path"), "name": source.get("name"),
            "nominal_width_mm": row.get("nominal_width_mm"),
            "height_mm": row.get("height_mm"),
            "installation_width_mm": row.get("installation_width_mm"),
            "installation_height_mm": row.get("installation_height_mm"),
            "installation_depth_mm": row.get("installation_depth_mm"),
            "requested_tier_article": drawer_entry.article if drawer_entry else None,
            "requested_tier_name": drawer_entry.name if drawer_entry else None,
            "selected_article": (selected.get("article") if selected else None),
            "selected_item_id": (selected.get("id") if selected else None),
            "selection_status": "selected" if selected else (reason or "unresolved"),
            "resizable": False,
            "candidates": candidates[:5],
        })
    gaps = _facade_gaps(variant)
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "tier": tier_key,
        "facade": {
            "name": facade_entry.name if facade_entry else None,
            "article": facade_entry.article if facade_entry else None,
            "thickness_mm": facade_thickness,
        },
        "ldsp": {
            "name": ldsp_entry.name if ldsp_entry else None,
            "article": ldsp_entry.article if ldsp_entry else None,
            "thickness_status": "cad_thickness_assumed",
        },
        "hinges": {
            "article": hinge_entry.article if hinge_entry else None,
            "name": hinge_entry.name if hinge_entry else None,
            "quantity": hinge_total,
            "source_hinge_leaves": current_hinges,
            "rule": "<=900мм:2, <=1200мм:3, иначе 4 на створку",
            "doors": door_rows,
            "door_checks": hinge_checks,
            "verified_doors": sum(
                1 for row in hinge_checks if row.get("status") == "verified"
            ),
            "unverified_doors": sum(
                1 for row in hinge_checks if row.get("status") == "unverified"
            ),
            "incompatible_doors": sum(
                1 for row in hinge_checks if row.get("status") == "incompatible"
            ),
        },
        "handles": {
            "article": handle_entry.article if handle_entry else None,
            "name": handle_entry.name if handle_entry else None,
            "quantity": handles,
        },
        "edges": list(edge_totals.values()),
        "drawer_systems": drawer_systems,
        "facade_gaps": gaps,
        "issues": list(dict.fromkeys(issues)),
    }
    return variant, metadata


def export_variant(
    tree: dict,
    tier_key: str,
    output_dir: Path,
    *,
    catalog: dict[str, list[dict]] | None = None,
) -> dict:
    variant_tree, metadata = build_variant_tree(tree, tier_key, catalog=catalog)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / f"variant_{tier_key}_tree.json").write_text(
        json.dumps(variant_tree, ensure_ascii=False), encoding="utf-8"
    )
    (output_dir / f"variant_{tier_key}_construction.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return metadata
