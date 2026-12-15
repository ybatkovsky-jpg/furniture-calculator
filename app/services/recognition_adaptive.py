"""Адаптивное геометрическое уточнение без фиксированных RGB-цветов.

Палитра листа изучается по самой картинке: фон, две основные заливки
корпуса/фасадов и остальные цвета. Для многоцветных сканов/фото
уточнение отключается; для плоских CAD-листов линии, ниши, техника и
декор находятся по компонентам и геометрии, а не по заранее заданным
цветам контрольного генератора.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from app.services.recognition_metrics import bbox_pct_to_pixels

PALETTE_MAX_COLORS = 512


def _bbox_pct(
    x: int, y: int, w: int, h: int, image_width: int, image_height: int
) -> list[float]:
    return [
        round(x / image_width * 100, 3),
        round(y / image_height * 100, 3),
        round(w / image_width * 100, 3),
        round(h / image_height * 100, 3),
    ]


def _color_mask(
    array: np.ndarray, color: tuple[int, int, int], tolerance: int = 6
) -> np.ndarray:
    target = np.array(color, dtype=np.int16)
    return (
        np.abs(array.astype(np.int16) - target) <= tolerance
    ).all(axis=2)


def _luma(color: tuple[int, int, int]) -> float:
    return (
        0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
    )


def _saturation(color: tuple[int, int, int]) -> int:
    return max(color) - min(color)


def learn_palette(array: np.ndarray) -> dict[str, Any] | None:
    """Вернуть палитру плоского листа или None для сложной картинки."""
    sample = array[::8, ::8].reshape(-1, 3)
    colors, counts = np.unique(sample, axis=0, return_counts=True)
    if len(colors) > PALETTE_MAX_COLORS:
        return None
    order = np.argsort(-counts)
    colors = colors[order]
    counts = counts[order]
    total = int(sample.shape[0])
    background = tuple(int(value) for value in colors[0])
    primary: set[tuple[int, int, int]] = set()
    for color, count in zip(colors[1:], counts[1:]):
        if count < max(10, total * 0.002):
            continue
        if float(color.mean()) >= 200:
            primary.add(tuple(int(value) for value in color))
            if len(primary) == 2:
                break
    palette = [
        (tuple(int(value) for value in color), int(count))
        for color, count in zip(colors, counts)
        if count >= max(10, total * 0.0005)
    ][:16]
    return {
        "background": background,
        "primary": primary,
        "colors": palette,
        "unique_colors": len(colors),
    }


def _clip_bbox(
    bbox: list[float], module_bbox: list[float]
) -> list[float] | None:
    x0 = max(float(bbox[0]), float(module_bbox[0]))
    y0 = max(float(bbox[1]), float(module_bbox[1]))
    x1 = min(
        float(bbox[0]) + float(bbox[2]),
        float(module_bbox[0]) + float(module_bbox[2]),
    )
    y1 = min(
        float(bbox[1]) + float(bbox[3]),
        float(module_bbox[1]) + float(module_bbox[3]),
    )
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def postprocess_complex_prediction(
    prediction: dict[str, Any],
) -> dict[str, Any]:
    """Поправить типичные ошибки VLM на многоракурсных реальных листах.

    1. `other` (кровать, перегородка, панель) не является корпусным
       модулем и не должен попадать в расчёт мебели.
    2. Дочерние боксы обрезаются по корпусу: VLM часто захватывает
       размерные линии за пределами фасада.
    3. Если один door-бокс занимает почти весь корпус, это обычно
       пара створок, слитая в один бокс; делим её пополам и помечаем
       `split_from_single_bbox` для проверки менеджером.
    """
    modules = []
    for module in prediction.get("modules") or []:
        if not isinstance(module, dict):
            continue
        if str(module.get("class") or "").casefold() == "other":
            continue
        module_bbox = module.get("bbox_pct") or [0, 0, 0, 0]
        merged = dict(module)
        for field in ("doors", "drawers"):
            children = []
            for child in module.get(field) or []:
                if not isinstance(child, dict):
                    continue
                clipped = _clip_bbox(
                    child.get("bbox_pct") or [0, 0, 0, 0],
                    module_bbox,
                )
                if clipped is None:
                    continue
                children.append({**child, "bbox_pct": clipped})
            if (
                field == "doors"
                and len(children) == 1
                and float(children[0]["bbox_pct"][2])
                > float(module_bbox[2]) * 0.55
                and float(children[0]["bbox_pct"][3])
                > float(module_bbox[3]) * 0.50
            ):
                bbox = children[0]["bbox_pct"]
                half = float(bbox[2]) / 2.0
                children = [
                    {
                        **children[0],
                        "bbox_pct": [bbox[0], bbox[1], half, bbox[3]],
                        "split_from_single_bbox": True,
                    },
                    {
                        **children[0],
                        "bbox_pct": [
                            float(bbox[0]) + half,
                            bbox[1], half, bbox[3],
                        ],
                        "split_from_single_bbox": True,
                    },
                ]
            if field == "doors":
                merged["doors"] = children
            else:
                merged["drawers"] = children
        modules.append(merged)
    result = dict(prediction)
    result["modules"] = modules
    return result


def _candidate_colors(
    context: dict[str, Any],
    *,
    min_luma: float = 0.0,
    exclude: set[tuple[int, int, int]] | None = None,
) -> list[tuple[int, int, int]]:
    exclude = (exclude or set()) | {context["background"]}
    return [
        color for color, _count in context["colors"]
        if color not in exclude and color not in context["primary"]
        and _luma(color) >= min_luma
    ]


def _components(
    region: np.ndarray,
    color: tuple[int, int, int],
    *,
    tolerance: int = 8,
    min_area: int = 40,
    min_fill: float = 0.0,
) -> list[dict[str, int]]:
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
            "x": x, "y": y, "w": w, "h": h, "area": area,
        })
    return result


def _merge_components(
    components: list[dict[str, int]],
    image_width: int,
    image_height: int,
    module_box: tuple[int, int, int, int],
    *,
    max_gap_fraction: float = 0.15,
) -> list[dict[str, Any]]:
    mx, my, _mw, mh = module_box
    groups: list[dict[str, int]] = []
    max_gap = max(2, int(mh * max_gap_fraction))
    for item in components:
        merged_into = None
        for group in groups:
            overlap = max(
                0, min(item["x"] + item["w"], group["x"] + group["w"])
                - max(item["x"], group["x"])
            )
            if overlap < 0.5 * min(item["w"], group["w"]):
                continue
            gap = max(
                item["y"] - (group["y"] + group["h"]),
                group["y"] - (item["y"] + item["h"]), 0,
            )
            if gap <= max_gap:
                merged_into = group
                break
        if merged_into is None:
            groups.append(dict(item))
        else:
            right = max(
                merged_into["x"] + merged_into["w"],
                item["x"] + item["w"],
            )
            bottom = max(
                merged_into["y"] + merged_into["h"],
                item["y"] + item["h"],
            )
            merged_into["x"] = min(merged_into["x"], item["x"])
            merged_into["y"] = min(merged_into["y"], item["y"])
            merged_into["w"] = right - merged_into["x"]
            merged_into["h"] = bottom - merged_into["y"]
    return [
        {
            "bbox_pct": _bbox_pct(
                mx + group["x"], my + group["y"],
                group["w"], group["h"],
                image_width, image_height,
            ),
            "x": mx + group["x"], "y": my + group["y"],
            "w": group["w"], "h": group["h"],
        }
        for group in groups
    ]


def _detect_shelves(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
    context: dict[str, Any],
) -> list[dict[str, Any]]:
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    if region.size == 0:
        return []
    inner_top = max(1, int(mh * 0.06))
    inner_bottom = min(mh - 1, int(mh * 0.94))
    min_run = max(8, int(mw * 0.30))
    max_band = max(6, int(mh * 0.05))
    result: list[dict[str, Any]] = []
    for color in _candidate_colors(context, min_luma=60):
        mask = _color_mask(region, color, 6)
        if not mask.any():
            continue
        # Цвет с длинными вертикальными линиями — профиль/перегородка/рамка,
        # а не полка: он не должен давать горизонтальные кандидаты.
        if int(mask.sum(axis=0).max()) >= max(4, int(mh * 0.30)):
            continue
        rows = np.flatnonzero(mask.sum(axis=1) >= min_run)
        rows = rows[
            (rows >= inner_top) & (rows <= inner_bottom)
        ]
        if len(rows) == 0:
            continue
        bands: list[list[int]] = []
        for row in rows:
            if bands and row - bands[-1][-1] <= 2:
                bands[-1].append(int(row))
            else:
                bands.append([int(row)])
        for band in bands:
            if len(band) > max_band:
                continue
            rows_mask = mask[band]
            xs = np.flatnonzero(rows_mask.any(axis=0))
            if len(xs) == 0 or len(xs) < min_run:
                continue
            center = (min(band) + max(band)) / 2
            top = max(my, my + round(center - 3))
            x = mx + int(xs.min())
            width = int(xs.max() - xs.min() + 1)
            result.append({
                "bbox_pct": _bbox_pct(
                    x, top, width, 6,
                    array.shape[1], array.shape[0],
                ),
                "glass": _saturation(color) > 30,
            })
    # Один и тот же кандидат мог встретиться у соседних оттенков.
    unique: list[dict[str, Any]] = []
    for item in result:
        x, y, _w, _h = item["bbox_pct"]
        if any(
            abs(x - other["bbox_pct"][0]) < 0.8
            and abs(y - other["bbox_pct"][1]) < 0.8
            for other in unique
        ):
            continue
        unique.append(item)
    return unique


def _niche_groups(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
    context: dict[str, Any],
) -> tuple[list[dict[str, Any]], set[tuple[int, int, int]]]:
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    best_color = None
    best_components: list[dict[str, int]] = []
    best_area = 0
    for color in _candidate_colors(context):
        if float(np.mean(color)) < 130:
            continue
        components = _components(
            region, color, min_area=max(
                80, int(mw * mh * 0.005)
            ), min_fill=0.35,
        )
        area = sum(item["area"] for item in components)
        if area > best_area:
            best_area = area
            best_color = color
            best_components = components
    if best_color is None or best_area < mw * mh * 0.15:
        return [], set()
    groups = _merge_components(
        best_components, array.shape[1], array.shape[0], module_box
    )
    niches = [
        {"bbox_pct": group["bbox_pct"]} for group in groups
    ]
    return niches, {best_color}


def _equipment_class(module: dict[str, Any]) -> str:
    classes = {
        str(item.get("class") or "").casefold()
        for item in module.get("equipment") or []
        if isinstance(item, dict)
    }
    classes.discard("")
    if len(classes) == 1:
        return next(iter(classes))
    purpose = str(module.get("purpose") or "").casefold()
    if "мойк" in purpose or "раковин" in purpose:
        return "sink"
    if "холод" in purpose or "fridge" in purpose:
        return "fridge"
    if "духов" in purpose or "духовк" in purpose:
        return "oven"
    return "equipment"


def _detect_equipment(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
    context: dict[str, Any],
    module: dict[str, Any],
    niche_colors: set[tuple[int, int, int]],
) -> list[dict[str, Any]]:
    purpose = str(module.get("purpose") or "").casefold()
    has_vlm = bool(module.get("equipment"))
    hint = any(
        token in purpose for token in
        ("мойк", "раковин", "холод", "духов", "духовк", "oven", "sink", "fridge")
    )
    if not has_vlm and not hint:
        return []
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    candidate_colors = _candidate_colors(
        context, exclude=niche_colors
    )
    components: list[dict[str, int]] = []
    for color in candidate_colors:
        for item in _components(
            region, color, tolerance=10,
            min_area=max(40, int(mw * mh * 0.004)),
            min_fill=0.45,
        ):
            if item["w"] < max(4, int(mw * 0.05)):
                continue
            if item["h"] < max(4, int(mh * 0.06)):
                continue
            components.append(item)
    if not components:
        return []
    groups = _merge_components(
        components, array.shape[1], array.shape[0], module_box
    )
    equipment_class = _equipment_class(module)
    return [
        {"class": equipment_class, "bbox_pct": group["bbox_pct"]}
        for group in groups
    ]


def _detect_decor(
    array: np.ndarray,
    module_box: tuple[int, int, int, int],
    context: dict[str, Any],
    niche_boxes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    mx, my, mw, mh = module_box
    region = array[my:my + mh, mx:mx + mw]
    result: list[dict[str, Any]] = []
    for color in _candidate_colors(context, min_luma=60):
        for item in _components(
            region, color, tolerance=8,
            min_area=20,
        ):
            if item["w"] > mw * 0.08 or item["h"] < mh * 0.30:
                continue
            # Вертикальная рамка ниши — не декор.
            x0 = mx + item["x"]
            x1 = x0 + item["w"]
            niche_pixels = [
                bbox_pct_to_pixels(
                    box, array.shape[1], array.shape[0]
                )
                for box in niche_boxes
            ]
            if any(
                max(
                    0,
                    min(x1, box[0] + box[2]) - max(x0, box[0]),
                )
                > 0.5 * item["w"]
                for box in niche_pixels
                if box
            ):
                continue
            result.append({
                "bbox_pct": _bbox_pct(
                    x0, my + item["y"], item["w"], item["h"],
                    array.shape[1], array.shape[0],
                ),
            })
    unique: list[dict[str, Any]] = []
    for item in result:
        x, y, w, _h = item["bbox_pct"]
        if any(
            abs(x - other["bbox_pct"][0]) < 0.4
            and abs(y - other["bbox_pct"][1]) < 0.4
            and abs(w - other["bbox_pct"][2]) < 0.4
            for other in unique
        ):
            continue
        unique.append(item)
    return unique


def refine_prediction(
    prediction: dict[str, Any],
    image_path: str | Path,
) -> dict[str, Any]:
    path = Path(image_path)
    with Image.open(path) as image:
        image = image.convert("RGB")
        image_width, image_height = image.size
        array = np.asarray(image)
    context = learn_palette(array)
    if context is None:
        processed = postprocess_complex_prediction(prediction)
        processed["recognizer"] = {
            **(prediction.get("recognizer") or {}),
            "geometry_refiner": "complex_postprocess",
        }
        return processed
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
        mx, my, mw, mh = (round(value) for value in bbox)
        module_box = (mx, my, max(1, mw), max(1, mh))
        shelves = _detect_shelves(array, module_box, context)
        module_class = str(module.get("class") or "").casefold()
        purpose = str(module.get("purpose") or "").casefold()
        niche_suspect = "appliance" in module_class or "духов" in purpose
        niches, niche_colors = (
            _niche_groups(array, module_box, context)
            if niche_suspect else ([], set())
        )
        equipment = _detect_equipment(
            array, module_box, context, module, niche_colors
        )
        decor = _detect_decor(
            array, module_box, context,
            [item["bbox_pct"] for item in niches],
        )
        merged = dict(module)
        merged["shelves"] = shelves
        merged["niches"] = niches
        merged["equipment"] = equipment
        doors = list(module.get("doors") or [])
        if shelves and any(item.get("glass") for item in shelves) and not doors:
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
        "geometry_refiner": "opencv_adaptive_palette",
        "unique_colors": context["unique_colors"],
    }
    return result


__all__ = ["learn_palette", "refine_prediction"]
