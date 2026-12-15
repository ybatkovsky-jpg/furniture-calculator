"""Геометрическое уточнение VLM по линиям и заливкам технического листа.

Это не подмена распознавания: границы корпусов/дверей/ящиков берутся
из VLM, а полки/ниши/техника/декор уточняются по пиксельной геометрии.
Для фото/рендеров не применяется — там другая маршрутизация.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from app.services.recognition_metrics import bbox_pct_to_pixels

COLORS = {
    "glass_shelf": (60, 130, 170),
    "shelf": (90, 90, 90),
    "niche": (205, 195, 178),
    "oven": (45, 48, 52),
    "sink": (190, 200, 205),
    "fridge": (205, 210, 214),
    "profile": (75, 76, 78),
    "partition": (70, 70, 70),
}
PALETTE_MIN_SHARE = 0.03


def _color_mask(array: np.ndarray, color: tuple[int, int, int], tolerance: int = 12) -> np.ndarray:
    target = np.array(color, dtype=np.int16)
    difference = np.abs(array.astype(np.int16) - target)
    return (difference <= tolerance).all(axis=2)


def _bbox_pct(
    x: int, y: int, w: int, h: int, image_width: int, image_height: int
) -> list[float]:
    return [
        round(x / image_width * 100, 3),
        round(y / image_height * 100, 3),
        round(w / image_width * 100, 3),
        round(h / image_height * 100, 3),
    ]


def _detect_shelves(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
) -> list[dict[str, Any]]:
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    if region.size == 0:
        return []
    glass = _color_mask(region, COLORS["glass_shelf"], 10)
    gray = _color_mask(region, COLORS["shelf"], 5)
    mask = glass | gray
    if not mask.any():
        return []
    inner_top = max(1, int(mh * 0.06))
    inner_bottom = min(mh - 1, int(mh * 0.94))
    min_run = max(8, int(mw * 0.30))
    candidate_rows = []
    for y in range(inner_top, inner_bottom):
        row = mask[y]
        indexes = np.flatnonzero(row)
        if len(indexes) < min_run:
            continue
        # Профили/стеклодержатели могут разрывать линию на участки:
        # берём общий охват строки, а не только один непрерывный отрезок.
        best_start, best_stop = int(indexes.min()), int(indexes.max())
        candidate_rows.append((y, best_start, best_stop, bool(glass[y].any())))
    bands: list[list[tuple[int, int, int, bool]]] = []
    for row in candidate_rows:
        if bands and row[0] - bands[-1][-1][0] <= 2:
            bands[-1].append(row)
        else:
            bands.append([row])
    result = []
    for band in bands:
        ys = [row[0] for row in band]
        xs = [row[1] for row in band]
        xe = [row[2] for row in band]
        center = (min(ys) + max(ys)) / 2
        # В B3D/эталонах полка имеет видимую полосу 6 px.
        top = max(my, my + int(round(center - 3)))
        height = max(4, max(ys) - min(ys) + 1 + 4)
        x = mx + min(xs)
        width = max(xe) - min(xs) + 1
        result.append({
            "bbox_pct": _bbox_pct(
                x, top, width, height,
                array.shape[1], array.shape[0],
            ),
            "glass": any(row[3] for row in band),
        })
    return result


def _detect_color_components(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
    color: tuple[int, int, int],
    *,
    tolerance: int = 12,
    min_area: int = 80,
    min_fill: float = 0.0,
) -> list[dict[str, Any]]:
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    mask = _color_mask(region, color, tolerance).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask)
    result = []
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if area < min_area:
            continue
        if w * h and area / (w * h) < min_fill:
            continue
        result.append({
            "bbox_pct": _bbox_pct(
                mx + x, my + y, w, h,
                array.shape[1], array.shape[0],
            ),
            "area": area,
        })
    return result


def _detect_decor(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
) -> list[dict[str, Any]]:
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    mask = (
        _color_mask(region, COLORS["profile"], 10)
        | _color_mask(region, COLORS["partition"], 10)
    ).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask)
    result = []
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if area < 20:
            continue
        if w > mw * 0.08 or h < mh * 0.30:
            continue
        result.append({
            "bbox_pct": _bbox_pct(
                mx + x, my + y, w, h,
                array.shape[1], array.shape[0],
            ),
        })
    return result


def _merge_boxes(
    items: list[dict[str, Any]],
    module_height_pct: float,
    max_gap_fraction: float = 0.15,
) -> list[dict[str, float]]:
    """Склеить части одного объекта, разрезанного линией/полкой."""
    groups: list[dict[str, float]] = []
    max_gap = max(0.5, module_height_pct * max_gap_fraction)
    for item in items:
        x, y, w, h = item["bbox_pct"]
        merged_into = None
        for group in groups:
            overlap = max(
                0.0, min(x + w, group["x"] + group["w"])
                - max(x, group["x"])
            )
            if overlap < 0.5 * min(w, group["w"]):
                continue
            vertical_gap = max(
                y - (group["y"] + group["h"]),
                group["y"] - (y + h), 0.0,
            )
            if vertical_gap <= max_gap:
                merged_into = group
                break
        if merged_into is None:
            groups.append({"x": x, "y": y, "w": w, "h": h})
        else:
            right = max(merged_into["x"] + merged_into["w"], x + w)
            bottom = max(merged_into["y"] + merged_into["h"], y + h)
            merged_into["x"] = min(merged_into["x"], x)
            merged_into["y"] = min(merged_into["y"], y)
            merged_into["w"] = right - merged_into["x"]
            merged_into["h"] = bottom - merged_into["y"]
    return groups


def refine_prediction(
    prediction: dict[str, Any],
    image_path: str | Path,
) -> dict[str, Any]:
    """Заменить геометрию полок/ниш/техники/декора на проверенную."""
    path = Path(image_path)
    with Image.open(path) as image:
        image = image.convert("RGB")
        image_width, image_height = image.size
        array = np.asarray(image)
    front = (
        np.abs(array.astype(np.int16) - np.array([246, 242, 233])).max(axis=2)
        <= 8
    )
    body = (
        np.abs(array.astype(np.int16) - np.array([232, 226, 214])).max(axis=2)
        <= 8
    )
    palette_share = float((front | body).mean())
    if palette_share < PALETTE_MIN_SHARE:
        # Сканы/фото без цветовой CAD-палитры не уточняем: иначе
        # геометрический фильтр может удалить реальные полки.
        skipped = dict(prediction)
        skipped["recognizer"] = {
            **(prediction.get("recognizer") or {}),
            "geometry_refiner": "skipped_low_palette",
            "palette_share": round(palette_share, 4),
        }
        return skipped
    modules = []
    top_decor: list[dict[str, Any]] = []
    for module in prediction.get("modules") or []:
        if not isinstance(module, dict):
            continue
        bbox = bbox_pct_to_pixels(
            module.get("bbox_pct"), image_width, image_height
        )
        if not bbox:
            modules.append(dict(module))
            continue
        mx, my, mw, mh = (int(round(value)) for value in bbox)
        module_box = (mx, my, max(1, mw), max(1, mh))
        shelves = _detect_shelves(array, module_box)
        niches_components = _detect_color_components(
            array, module_box, COLORS["niche"], tolerance=10,
            min_area=max(200, int(mw * mh * 0.08)),
            min_fill=0.35,
        )
        # Полкодержатели/полки могут разрезать заливку ниши на части:
        # объединяем компоненты с общим горизонтальным охватом.
        niche_groups = _merge_boxes(
            niches_components, mh / image_height * 100
        )
        niches = [
            {"bbox_pct": [
                round(group["x"], 3), round(group["y"], 3),
                round(group["w"], 3), round(group["h"], 3),
            ]}
            for group in niche_groups
        ]
        equipment = []
        for name in ("oven", "sink", "fridge"):
            components = _detect_color_components(
                array, module_box, COLORS[name], tolerance=14,
                min_area=max(80, int(mw * mh * 0.004)),
                min_fill=0.45,
            )
            for group in _merge_boxes(
                components, mh / image_height * 100
            ):
                equipment.append({
                    "class": name,
                    "bbox_pct": [
                        round(group["x"], 3), round(group["y"], 3),
                        round(group["w"], 3), round(group["h"], 3),
                    ],
                })
        decor = _detect_decor(array, module_box)
        merged = dict(module)
        merged["shelves"] = shelves
        merged["niches"] = niches
        merged["equipment"] = equipment
        doors = list(module.get("doors") or [])
        if shelves and any(item.get("glass") for item in shelves) and not doors:
            # Стеклянная витрина с полками: видимая стеклянная дверь.
            inset_x = max(1, int(mw * 0.02))
            inset_y = max(1, int(mh * 0.02))
            doors.append({
                "bbox_pct": _bbox_pct(
                    mx + inset_x, my + inset_y,
                    max(1, mw - 2 * inset_x),
                    max(1, mh - 2 * inset_y),
                    image_width, image_height,
                ),
                "glass": True,
                "inferred_from_glass_shelves": True,
            })
        merged["doors"] = doors
        modules.append(merged)
        top_decor.extend(decor)
    result = dict(prediction)
    result["modules"] = modules
    result["equipment"] = []
    result["decor"] = top_decor
    result["recognizer"] = {
        **(prediction.get("recognizer") or {}),
        "geometry_refiner": "opencv_color_lines",
        "palette_share": round(palette_share, 4),
    }
    return result


__all__ = ["refine_prediction"]
