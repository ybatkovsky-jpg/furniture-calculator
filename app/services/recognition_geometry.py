"""Программная геометрия чертежей: линии, контуры, фасады, размерные цепочки.

Модуль не заменяет vision-модель и не выдаёт найденные программно элементы
за непосредственно распознанные. Его результаты — кандидаты и предложения
с происхождением `proposed`; подтверждает их менеджер.

Для растровых листов используется OpenCV (Canny-контуры и сетка
горизонтальных/вертикальных линий), для векторных PDF — PyMuPDF
(`extract_vector_page`), без повторного рендера.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from app.services.observation_grouping import group_raw_observation
from app.services.recognition_vector_pdf import extract_vector_page

IOU_MATCH = 0.5


def _pct_box(
    x: float, y: float, w: float, h: float, width: float, height: float
) -> dict[str, float]:
    return {
        "x": round(x / width * 100, 3),
        "y": round(y / height * 100, 3),
        "w": round(w / width * 100, 3),
        "h": round(h / height * 100, 3),
    }


def _area(box: dict[str, Any]) -> float:
    return max(0.0, float(box.get("w") or 0)) * max(0.0, float(box.get("h") or 0))


def _iou(first: dict[str, Any], second: dict[str, Any]) -> float:
    ax, ay = float(first.get("x") or 0), float(first.get("y") or 0)
    aw, ah = float(first.get("w") or 0), float(first.get("h") or 0)
    bx, by = float(second.get("x") or 0), float(second.get("y") or 0)
    bw, bh = float(second.get("w") or 0), float(second.get("h") or 0)
    left, top = max(ax, bx), max(ay, by)
    right, bottom = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union > 0 else 0.0


def _contains(outer: dict[str, Any], inner: dict[str, Any], tolerance: float = 0.5) -> bool:
    ox, oy = float(outer.get("x") or 0), float(outer.get("y") or 0)
    ow, oh = float(outer.get("w") or 0), float(outer.get("h") or 0)
    ix, iy = float(inner.get("x") or 0), float(inner.get("y") or 0)
    iw, ih = float(inner.get("w") or 0), float(inner.get("h") or 0)
    return (
        ix >= ox - tolerance
        and iy >= oy - tolerance
        and ix + iw <= ox + ow + tolerance
        and iy + ih <= oy + oh + tolerance
    )


def _dedupe(boxes: list[dict[str, Any]], threshold: float = 0.92) -> list[dict[str, Any]]:
    ordered = sorted(boxes, key=lambda item: _area(item.get("bbox_pct") or {}), reverse=True)
    kept: list[dict[str, Any]] = []
    for box in ordered:
        candidate = box.get("bbox_pct") or {}
        if any(
            _iou(candidate, existing.get("bbox_pct") or {}) >= threshold
            for existing in kept
        ):
            continue
        kept.append(box)
    return kept


def _detect_raster_boxes(
    rgb: np.ndarray,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    height, width = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    total = float(width * height)
    min_w = max(10.0, width * 0.015)
    min_h = max(10.0, height * 0.015)
    boxes: list[dict[str, Any]] = []

    # 1. Внешние прямоугольные контуры: модули, двери, ящики.
    edges = cv2.Canny(gray, 30, 100)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _hierarchy = cv2.findContours(
        edges, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE
    )
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue
        approx = cv2.approxPolyDP(contour, 0.015 * perimeter, True)
        x, y, box_w, box_h = cv2.boundingRect(approx)
        if box_w < min_w or box_h < min_h:
            continue
        area = float(box_w * box_h)
        if area < total * 0.0004 or area > total * 0.20:
            continue
        if cv2.contourArea(contour) / area < 0.72:
            continue
        boxes.append({
            "bbox_pct": _pct_box(x, y, box_w, box_h, width, height),
            "source": "opencv_contour",
            "area_ratio": round(area / total, 5),
        })

    # 2. Ячейки сетки горизонтальных/вертикальных линий: разрезы ящиков,
    # створок, полок и границы корпусов.
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 10
    )
    h_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(15, width // 60), 1)
    )
    v_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (1, max(15, height // 60))
    )
    h_lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel)
    v_lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, v_kernel)
    line_mask = cv2.bitwise_or(h_lines, v_lines)
    line_mask = cv2.morphologyEx(
        line_mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)
    )
    line_mask = cv2.dilate(line_mask, np.ones((3, 3), np.uint8), iterations=1)
    inverse = cv2.bitwise_not(line_mask)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        inverse, 8
    )
    for index in range(1, count):
        x, y, box_w, box_h, cell_area = (
            int(value) for value in stats[index]
        )
        if box_w < min_w or box_h < min_h:
            continue
        if cell_area < total * 0.0005 or cell_area > total * 0.12:
            continue
        if cell_area / float(box_w * box_h) < 0.7:
            continue
        boxes.append({
            "bbox_pct": _pct_box(x, y, box_w, box_h, width, height),
            "source": "opencv_line_cell",
            "area_ratio": round(cell_area / total, 5),
        })

    # 3. Отрезки линий для диагностики и размерных цепочек.
    segments: list[dict[str, Any]] = []
    min_length = max(15.0, min(width, height) * 0.04)
    hough = cv2.HoughLinesP(
        edges,
        1,
        np.pi / 180,
        threshold=60,
        minLineLength=int(min_length),
        maxLineGap=6,
    )
    for x1, y1, x2, y2 in (
        hough.reshape(-1, 4) if hough is not None else []
    ):
        dx, dy = abs(int(x2) - int(x1)), abs(int(y2) - int(y1))
        if dy <= 2:
            orientation = "horizontal"
        elif dx <= 2:
            orientation = "vertical"
        else:
            continue
        segments.append({
            "orientation": orientation,
            "start": [int(x1), int(y1)],
            "end": [int(x2), int(y2)],
            "length_px": round(float((dx * dx + dy * dy) ** 0.5), 2),
        })
    segments.sort(key=lambda item: item["length_px"], reverse=True)
    return _dedupe(boxes), segments[:2000], {
        "contour_boxes": sum(
            1 for box in boxes if box["source"] == "opencv_contour"
        ),
        "line_cells": sum(
            1 for box in boxes if box["source"] == "opencv_line_cell"
        ),
        "horizontal": sum(
            1 for item in segments if item["orientation"] == "horizontal"
        ),
        "vertical": sum(
            1 for item in segments if item["orientation"] == "vertical"
        ),
    }


def detect_raster_geometry(
    image_path: str | Path,
    *,
    max_side: int = 1800,
    max_boxes: int = 300,
) -> dict[str, Any]:
    """Найти линии, прямоугольные контуры и ячейки на растровом чертеже."""
    with Image.open(image_path) as source:
        rgb_image = source.convert("RGB")
        original_size = rgb_image.size
        if max(original_size) > max_side:
            scale = max_side / float(max(original_size))
            rgb_image = rgb_image.resize(
                (
                    max(1, round(original_size[0] * scale)),
                    max(1, round(original_size[1] * scale)),
                ),
                Image.Resampling.LANCZOS,
            )
        array = np.array(rgb_image)
    boxes, segments, counts = _detect_raster_boxes(array)
    package = []
    for index, box in enumerate(boxes[:max_boxes], start=1):
        package.append({
            "id": f"G{index}",
            **box,
            "role_guess": "facade_candidate",
        })
    counts["contour_boxes"] = sum(
        1 for box in package if box.get("source") == "opencv_contour"
    )
    counts["line_cells"] = sum(
        1 for box in package if box.get("source") == "opencv_line_cell"
    )
    return {
        "kind": "raster",
        "method": "opencv_contours_and_line_grid",
        "image_size": list(original_size),
        "analysis_size": [int(array.shape[1]), int(array.shape[0])],
        "boxes": package,
        "lines": segments,
        "line_counts": counts,
        "dimension_chains": [],
        "caution": (
            "это программные кандидаты, а не наблюдения модели; "
            "элементы получают происхождение proposed"
        ),
    }


def _vector_boxes(data: dict[str, Any]) -> list[dict[str, Any]]:
    page_w, page_h = (float(value) for value in data.get("page_size_pt") or [1, 1])
    total = page_w * page_h
    boxes: list[dict[str, Any]] = []
    for rect in data.get("rectangles") or []:
        try:
            x1, y1, x2, y2 = (float(value) for value in rect["bbox"])
        except (KeyError, TypeError, ValueError):
            continue
        box_w, box_h = x2 - x1, y2 - y1
        if box_w <= 0 or box_h <= 0:
            continue
        area = box_w * box_h
        if area < total * 0.0002 or area > total * 0.25:
            continue
        boxes.append({
            "bbox_pct": _pct_box(x1, y1, box_w, box_h, page_w, page_h),
            "source": "pdf_vector_rect",
            "area_ratio": round(area / total, 5),
            "kind_hint": rect.get("kind"),
        })
    boxes = _dedupe(boxes, threshold=0.95)
    # Вложенность: внешние прямоугольники — кандидаты корпусов,
    # вложенные — кандидаты фасадов.
    for index, box in enumerate(boxes):
        box["id"] = f"V{index + 1}"
        box["parent_id"] = None
        box["role_guess"] = "carcass_candidate"
        box_area = _area(box["bbox_pct"])
        best_parent = None
        best_area = None
        for other_index, other in enumerate(boxes):
            if other_index == index:
                continue
            other_area = _area(other["bbox_pct"])
            if other_area <= box_area * 1.15:
                continue
            if not _contains(other["bbox_pct"], box["bbox_pct"]):
                continue
            if best_area is None or other_area < best_area:
                best_area = other_area
                best_parent = other
        if best_parent is not None:
            box["parent_id"] = best_parent["id"]
            box["role_guess"] = "facade_candidate"
    return boxes


def detect_vector_geometry(
    pdf_path: str | Path, page_index: int
) -> dict[str, Any]:
    """Извлечь геометрию векторного PDF напрямую, без рендера страницы."""
    data = extract_vector_page(pdf_path, page_index)
    boxes = _vector_boxes(data)
    return {
        "kind": "vector_pdf",
        "method": "pymupdf_get_drawings",
        "page_index": page_index,
        "page_size_pt": data.get("page_size_pt"),
        "boxes": boxes,
        "lines": data.get("lines") or [],
        "line_counts": {
            "horizontal": data.get("horizontal_lines", 0),
            "vertical": data.get("vertical_lines", 0),
        },
        "drawing_paths": data.get("drawing_paths", 0),
        "dimension_chains": data.get("dimension_chains") or [],
        "dimension_numbers": data.get("dimension_numbers") or [],
        "caution": (
            "прямоугольники PDF — программные кандидаты, "
            "не наблюдения модели; происхождение proposed"
        ),
    }


def _model_boxes(raw: dict[str, Any]) -> list[dict[str, Any]]:
    groups, _accounting = group_raw_observation(raw)
    boxes: list[dict[str, Any]] = []
    for group_index, group in enumerate(groups, start=1):
        group_id = f"C{group_index}"
        group_box = group.bbox_dict()
        if group_box.get("complete") and group_box.get("w"):
            boxes.append({
                "id": group_id,
                "class": "module",
                "zone": group.zone,
                "bbox": {
                    key: float(group_box.get(key) or 0)
                    for key in ("x", "y", "w", "h")
                },
                "origin": group.origin,
            })
        for child in group.children:
            child_box = child.bbox_dict()
            boxes.append({
                "id": f"{group_id}_f{child.source_index or child.index}",
                "class": child.kind,
                "zone": child.zone,
                "bbox": {
                    key: float(child_box.get(key) or 0)
                    for key in ("x", "y", "w", "h")
                },
                "origin": child.origin,
                "parent_id": group_id,
            })
    return boxes


def match_geometry_with_observation(
    geometry: dict[str, Any],
    raw_observation: dict[str, Any],
    *,
    iou_threshold: float = IOU_MATCH,
) -> dict[str, Any]:
    """Сопоставить программные кандидаты с корпусами/фасадами модели."""
    model_boxes = _model_boxes(raw_observation)
    matched: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    geometry_boxes = geometry.get("boxes") or []
    model_used: set[str] = set()
    for candidate in geometry_boxes:
        box = candidate.get("bbox_pct") or {}
        if not box.get("w") or not box.get("h"):
            continue
        best = None
        best_iou = 0.0
        for model in model_boxes:
            if (
                model["class"] == "module"
                and _area(box) < _area(model["bbox"]) * 0.75
            ):
                # Маленький кандидат не «совпадает» с целым корпусом
                # только потому, что лежит внутри него.
                continue
            score = _iou(box, model["bbox"])
            if score > best_iou:
                best_iou = score
                best = model
        if best is not None and best_iou >= iou_threshold:
            model_used.add(best["id"])
            matched.append({
                "geometry_id": candidate.get("id"),
                "model_id": best["id"],
                "model_class": best["class"],
                "iou": round(best_iou, 3),
                "source": candidate.get("source"),
            })
            continue
        # Кандидат меньше наблюдения модели — возможно, пропущенный фасад
        # (ящик/дверь) внутри уже recognized корпуса.
        parent = None
        parent_area = None
        for model in model_boxes:
            if model["class"] != "module":
                continue
            if not _contains(model["bbox"], box):
                continue
            area = _area(model["bbox"])
            if parent_area is None or area < parent_area:
                parent = model
                parent_area = area
        if parent is not None:
            ratio = _area(box) / max(parent_area or 1.0, 1e-9)
            if ratio < 0.03 or ratio > 0.90:
                continue
            parent_box = parent["bbox"]
            kind = (
                "drawer"
                if float(box["h"]) <= float(parent_box["h"]) * 0.45
                and float(box["w"]) >= float(parent_box["w"]) * 0.45
                else "door"
            )
            proposals.append({
                "geometry_id": candidate.get("id"),
                "kind": kind,
                "zone": parent.get("zone") or "lower",
                "bbox_pct": box,
                "parent_id": parent["id"],
                "area_ratio_in_parent": round(ratio, 3),
                "source": candidate.get("source") or "geometry",
                "origin": "proposed",
                "geometry_role": "facade_proposal",
            })
            continue
        # Кандидат, содержащий наблюдения модели, — возможно, граница корпуса.
        contained = [
            model for model in model_boxes if _contains(box, model["bbox"])
        ]
        if contained:
            # Если это тот же контур, что и уже найденный корпус, не дублируем.
            if any(model["class"] == "module" for model in contained):
                continue
            union = {
                "x": min(model["bbox"]["x"] for model in contained),
                "y": min(model["bbox"]["y"] for model in contained),
                "w": max(
                    model["bbox"]["x"] + model["bbox"]["w"]
                    for model in contained
                ),
                "h": max(
                    model["bbox"]["y"] + model["bbox"]["h"]
                    for model in contained
                ),
            }
            union["w"] -= union["x"]
            union["h"] -= union["y"]
            if _iou(box, union) >= 0.55:
                continue
        area_ratio = float(candidate.get("area_ratio") or _area(box) / 10000.0)
        aspect = float(box["w"]) / max(float(box["h"]), 1e-9)
        if area_ratio < 0.005 or area_ratio > 0.15 or not (0.2 <= aspect <= 5.0):
            continue
        proposals.append({
            "geometry_id": candidate.get("id"),
            "kind": "carcass",
            "zone": (
                "upper" if float(box["y"]) < 35 else "lower"
            ),
            "bbox_pct": box,
            "parent_id": None,
            "area_ratio": round(area_ratio, 4),
            "source": candidate.get("source") or "geometry",
            "origin": "proposed",
            "geometry_role": "carcass_proposal",
        })
    return {
        "matched": matched,
        "proposals": proposals,
        "model_only": [
            {
                "id": model["id"],
                "class": model["class"],
                "origin": model["origin"],
            }
            for model in model_boxes
            if model["id"] not in model_used
        ],
        "counts": {
            "geometry_boxes": len(geometry_boxes),
            "model_boxes": len(model_boxes),
            "matched": len(matched),
            "proposed": len(proposals),
        },
    }


def apply_geometry_to_state(
    state: dict[str, Any],
    geometry: dict[str, Any],
    *,
    iou_threshold: float = IOU_MATCH,
) -> dict[str, Any]:
    """Добавить геометрические предложения в состояние рабочего стола.

    Принимаются только неподтверждённые кандидаты с происхождением
    `proposed`; существующие ручные/распознанные элементы не меняются.
    """
    from app.services.recognition_workbench import _bbox

    # Сопоставление ведём по корпусам состояния, а не по пересобранным
    # группам: так сохраняются ручные границы и ID.
    model_boxes: list[dict[str, Any]] = []
    for carcass in state.get("carcasses") or []:
        box = _bbox(carcass.get("bbox_pct"))
        if box is None:
            continue
        carcass_id = str(carcass.get("id"))
        model_boxes.append({
            "id": carcass_id,
            "class": "module",
            "zone": carcass.get("zone") or "lower",
            "bbox": box,
            "origin": carcass.get("origin") or "recognized",
        })
        for child in carcass.get("children") or []:
            child_box = _bbox(child.get("bbox_pct"))
            if child_box is None:
                continue
            model_boxes.append({
                "id": f"{carcass_id}_f{child.get('source_index') or child.get('id')}",
                "class": child.get("kind") or "panel",
                "zone": child.get("zone") or carcass.get("zone") or "lower",
                "bbox": child_box,
                "origin": child.get("origin") or "recognized",
                "parent_id": carcass_id,
            })
    matched_by_geometry: set[str] = set()
    proposals: list[dict[str, Any]] = []
    for candidate in geometry.get("boxes") or []:
        box = candidate.get("bbox_pct") or {}
        if not box.get("w") or not box.get("h"):
            continue
        best = None
        best_iou = 0.0
        for model in model_boxes:
            if (
                model["class"] == "module"
                and _area(box) < _area(model["bbox"]) * 0.75
            ):
                continue
            score = _iou(box, model["bbox"])
            if score > best_iou:
                best_iou = score
                best = model
        if best is not None and best_iou >= iou_threshold:
            matched_by_geometry.add(str(candidate.get("id")))
            continue
        parent = None
        parent_area = None
        for model in model_boxes:
            if model["class"] != "module":
                continue
            if not _contains(model["bbox"], box):
                continue
            area = _area(model["bbox"])
            if parent_area is None or area < parent_area:
                parent = model
                parent_area = area
        if parent is not None:
            ratio = _area(box) / max(parent_area or 1.0, 1e-9)
            if ratio < 0.03 or ratio > 0.90:
                continue
            kind = (
                "drawer"
                if float(box["h"]) <= float(parent["bbox"]["h"]) * 0.45
                and float(box["w"]) >= float(parent["bbox"]["w"]) * 0.45
                else "door"
            )
            proposals.append({
                "geometry_id": candidate.get("id"),
                "kind": kind,
                "zone": parent.get("zone") or "lower",
                "bbox_pct": box,
                "parent_id": parent["id"],
                "source": candidate.get("source") or "geometry",
                "origin": "proposed",
                "geometry_role": "facade_proposal",
            })
            continue
        area_ratio = float(
            candidate.get("area_ratio") or _area(box) / 10000.0
        )
        aspect = float(box["w"]) / max(float(box["h"]), 1e-9)
        if (
            area_ratio < 0.005
            or area_ratio > 0.15
            or not (0.2 <= aspect <= 5.0)
        ):
            continue
        if any(
            model["class"] == "module" and _contains(box, model["bbox"])
            for model in model_boxes
        ):
            continue
        proposals.append({
            "geometry_id": candidate.get("id"),
            "kind": "carcass",
            "zone": "upper" if float(box["y"]) < 35 else "lower",
            "bbox_pct": box,
            "parent_id": None,
            "source": candidate.get("source") or "geometry",
            "origin": "proposed",
            "geometry_role": "carcass_proposal",
        })
    # Добавляем только новые предложения; повторный запуск не дублирует их.
    added: list[dict[str, Any]] = []
    next_child = int(state.get("next_child_id") or 1)
    for proposal in proposals:
        parent_id = proposal.get("parent_id")
        if parent_id is not None:
            carcass = next(
                (
                    item for item in state.get("carcasses") or []
                    if str(item.get("id")) == str(parent_id)
                ),
                None,
            )
            if carcass is None:
                continue
            duplicate = any(
                _iou(proposal["bbox_pct"], child.get("bbox_pct") or {}) >= 0.85
                for child in carcass.get("children") or []
            )
            if duplicate:
                continue
            next_child = max(
                next_child,
                max(
                    [
                        int(child.get("source_index") or child.get("id") or 0)
                        for child in carcass.get("children") or []
                    ] or [0]
                ) + 1,
            )
            child = {
                "id": next_child,
                "source_index": next_child,
                "index": next_child,
                "kind": proposal["kind"],
                "zone": proposal.get("zone") or carcass.get("zone") or "lower",
                "bbox_pct": dict(proposal["bbox_pct"]),
                "width_mm": None,
                "height_mm": None,
                "drawer_count": 1 if proposal["kind"] == "drawer" else 0,
                "opening": None,
                "is_glass": False,
                "is_corner": False,
                "origin": "proposed",
                "synthetic": False,
                "geometry_id": proposal.get("geometry_id"),
                "geometry_source": proposal.get("source"),
            }
            carcass.setdefault("children", []).append(child)
            next_child += 1
            added.append(child)
        else:
            # Новый корпус-кандидат: proposed, без фантомных размеров.
            candidate_box = proposal["bbox_pct"]
            duplicate = any(
                _iou(candidate_box, item.get("bbox_pct") or {}) >= 0.85
                for item in state.get("carcasses") or []
            )
            if duplicate:
                continue
            carcass = {
                "id": f"C{len(state.get('carcasses') or []) + 1}",
                "zone": proposal.get("zone") or "lower",
                "type": "open_unit",
                "bbox_pct": dict(candidate_box),
                "children": [],
                "origin": "proposed",
                "confirmed": False,
                "notes": ["геометрический кандидат — подтвердите границу"],
                "explicit": False,
                "geometry_id": proposal.get("geometry_id"),
                "geometry_source": proposal.get("source"),
            }
            state.setdefault("carcasses", []).append(carcass)
            added.append(carcass)
    state["next_child_id"] = next_child
    state["geometry"] = {
        "kind": geometry.get("kind"),
        "method": geometry.get("method"),
        "geometry_boxes": len(geometry.get("boxes") or []),
        "matched": len(matched_by_geometry),
        "proposed": len(added),
        "line_counts": geometry.get("line_counts") or {},
        "dimension_chains": len(geometry.get("dimension_chains") or []),
        "caution": geometry.get("caution"),
    }
    return {
        "state": state,
        "matched": len(matched_by_geometry),
        "added": added,
        "proposals": proposals,
    }


__all__ = [
    "apply_geometry_to_state",
    "detect_raster_geometry",
    "detect_vector_geometry",
    "match_geometry_with_observation",
]
