"""Двухэтапное распознавание: корпуса, затем каждый корпус крупно."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.services.recognition_engine import (
    analyze_prompt,
    analyze_structured,
    build_prompt,
)
from app.services.recognition_metrics import bbox_pct_to_pixels

MODULE_PROMPT = (
    Path("prompts/recognition_module.txt").read_text(encoding="utf-8")
)
CHILD_FIELDS = (
    "doors", "drawers", "shelves", "niches",
    "partitions", "equipment", "decor",
)


def _page_bbox_pct(
    bbox: Any, width: int, height: int
) -> tuple[float, float, float, float] | None:
    rect = bbox_pct_to_pixels(bbox, width, height)
    if not rect:
        return None
    x, y, w, h = rect
    return (
        x / width * 100,
        y / height * 100,
        w / width * 100,
        h / height * 100,
    )


def _crop_module(
    image_path: Path,
    bbox_pct: tuple[float, float, float, float],
    output: Path,
    *,
    padding_share: float = 0.08,
) -> tuple[Path, tuple[int, int, int, int], tuple[int, int]]:
    with Image.open(image_path) as image:
        image = image.convert("RGB")
        width, height = image.size
        x, y, w, h = bbox_pct
        x0 = max(0, int((x - w * padding_share) / 100 * width))
        y0 = max(0, int((y - h * padding_share) / 100 * height))
        x1 = min(width, int((x + w * (1 + padding_share)) / 100 * width))
        y1 = min(height, int((y + h * (1 + padding_share)) / 100 * height))
        if x1 <= x0 + 4 or y1 <= y0 + 4:
            raise ValueError("слишком маленький фрагмент модуля")
        crop = image.crop((x0, y0, x1, y1))
        max_side = 1600
        if max(crop.size) < 1000:
            scale = min(3.0, 1000 / max(crop.size))
            crop = crop.resize(
                (round(crop.width * scale), round(crop.height * scale)),
                Image.Resampling.LANCZOS,
            )
        elif max(crop.size) > max_side:
            scale = max_side / max(crop.size)
            crop = crop.resize(
                (round(crop.width * scale), round(crop.height * scale)),
                Image.Resampling.LANCZOS,
            )
        output.parent.mkdir(parents=True, exist_ok=True)
        crop.save(output, format="JPEG", quality=92)
        return output, (x0, y0, x1, y1), (width, height)


def _transform_children(
    children: list[dict[str, Any]] | None,
    crop_box: tuple[int, int, int, int],
    image_size: tuple[int, int],
) -> list[dict[str, Any]]:
    x0, y0, x1, y1 = crop_box
    width, height = image_size
    crop_width, crop_height = x1 - x0, y1 - y0
    result = []
    for child in children or []:
        if not isinstance(child, dict):
            continue
        bbox = child.get("bbox_pct")
        if not bbox:
            continue
        rect = bbox_pct_to_pixels(bbox, crop_width, crop_height)
        if not rect:
            continue
        cx, cy, cw, ch = rect
        page_x = (x0 + cx) / width * 100
        page_y = (y0 + cy) / height * 100
        page_w = cw / width * 100
        page_h = ch / height * 100
        item = dict(child)
        item["bbox_pct"] = [
            round(page_x, 3), round(page_y, 3),
            round(page_w, 3), round(page_h, 3),
        ]
        result.append(item)
    return result


def _merge_module(
    module: dict[str, Any],
    fragment: dict[str, Any],
    crop_box: tuple[int, int, int, int],
    image_size: tuple[int, int],
    image: Image.Image | None = None,
    domain: str = "render",
) -> dict[str, Any]:
    merged = dict(module)
    if fragment.get("class"):
        merged["class"] = fragment["class"]
    for field in CHILD_FIELDS:
        if field in fragment:
            merged[field] = _transform_children(
                fragment.get(field), crop_box, image_size
            )
    if fragment.get("materials"):
        merged["materials"] = fragment["materials"]
    if fragment.get("unconfirmed"):
        merged["unconfirmed"] = sorted(set(
            list(merged.get("unconfirmed") or [])
            + list(fragment.get("unconfirmed") or [])
        ))
    if fragment.get("confidence") is not None:
        merged["fragment_confidence"] = fragment.get("confidence")
    if fragment.get("notes"):
        merged["fragment_notes"] = fragment.get("notes")
    return _filter_and_refine(
        merged, module, image_size, image=image, domain=domain
    )


def _raw_page_bbox(module: dict[str, Any], size: tuple[int, int]):
    return _page_bbox_pct(module.get("bbox_pct"), *size)


def _filter_and_refine(
    module: dict[str, Any],
    source_module: dict[str, Any],
    image_size: tuple[int, int],
    *,
    image: Image.Image | None,
    domain: str,
) -> dict[str, Any]:
    """Геометрическая проверка фрагмента и привязка полок к линиям."""
    page_box = _raw_page_bbox(source_module, image_size)
    if page_box is None:
        return module
    mx, my, mw, mh = page_box
    if mw <= 0 or mh <= 0:
        return module
    cleaned = dict(module)
    for field, min_w, min_h, max_w, max_h in (
        ("doors", 0.04, 0.35, 1.0, 1.0),
        ("drawers", 0.20, 0.04, 1.0, 1.0),
        ("shelves", 0.35, 0.001, 1.0, 0.08),
        ("niches", 0.15, 0.12, 1.0, 1.0),
        ("partitions", 0.001, 0.40, 0.25, 1.0),
    ):
        if field not in cleaned:
            continue
        kept = []
        for child in cleaned.get(field) or []:
            bbox = child.get("bbox_pct")
            if not bbox:
                continue
            x, y, w, h = (float(v) for v in bbox)
            if mw and mh:
                if not (min_w <= w / mw <= max_w):
                    continue
                if not (min_h <= h / mh <= max_h):
                    continue
            # Элемент должен хотя бы центром попадать в корпус.
            cx, cy = x + w / 2, y + h / 2
            if not (
                mx - mw * 0.03 <= cx <= mx + mw * 1.03
                and my - mh * 0.03 <= cy <= my + mh * 1.03
            ):
                continue
            kept.append(child)
        cleaned[field] = kept
    if domain == "drawing" and image is not None:
        cleaned["shelves"] = _snap_shelves(
            cleaned.get("shelves") or [], page_box,
            image, image_size,
        )
    return cleaned


def _snap_shelves(
    shelves: list[dict[str, Any]],
    module_box: tuple[float, float, float, float],
    image: Image.Image,
    image_size: tuple[int, int],
) -> list[dict[str, Any]]:
    """Найти горизонтальные линии полок рядом с предсказанием VLM."""
    width, height = image_size
    mx, my, mw, mh = module_box
    x0 = max(0, int((mx + mw * 0.01) / 100 * width))
    x1 = min(width, int((mx + mw * 0.99) / 100 * width))
    y0_module = max(0, int(my / 100 * height))
    y1_module = min(height, int((my + mh) / 100 * height))
    if x1 <= x0 + 4 or y1_module <= y0_module + 4:
        return shelves
    gray = np.asarray(image.convert("L"))
    inner_width = max(1, x1 - x0)
    result = []
    for shelf in shelves:
        bbox = shelf.get("bbox_pct")
        if not bbox:
            continue
        _, sy, _, _ = (float(v) for v in bbox)
        sy_px = sy / 100 * height
        radius = max(6, int((y1_module - y0_module) * 0.08))
        search_start = max(y0_module, int(sy_px) - radius)
        search_end = min(y1_module - 1, int(sy_px) + radius)
        if search_end <= search_start:
            result.append(shelf)
            continue
        best_row = None
        best_run = None
        best_count = 0
        for row in range(search_start, search_end + 1):
            mask = gray[row, x0:x1] < 185
            count = int(mask.sum())
            if count <= best_count:
                continue
            # Самый длинный непрерывный участок строки.
            best_start = best_stop = -1
            start = None
            for index, value in enumerate(mask):
                if value and start is None:
                    start = index
                if start is not None and (not value or index == len(mask) - 1):
                    stop = index if value and index == len(mask) - 1 else index - 1
                    if stop - start > best_stop - best_start:
                        best_start, best_stop = start, stop
                    start = None
            run_length = best_stop - best_start + 1
            if run_length > best_count:
                best_count = run_length
                best_row = row
                best_run = (best_start, best_stop)
        if (
            best_row is None or best_run is None
            or best_count < inner_width * 0.35
        ):
            result.append(shelf)
            continue
        # Уточнить вертикальную полосу: соседние строки той же линии.
        band_start = best_row
        band_end = best_row
        while band_start > search_start:
            mask = gray[band_start - 1, x0:x1] < 185
            if int(mask.sum()) < best_count * 0.7:
                break
            band_start -= 1
        while band_end < search_end:
            mask = gray[band_end + 1, x0:x1] < 185
            if int(mask.sum()) < best_count * 0.7:
                break
            band_end += 1
        run_start, run_stop = best_run
        line_height = max(1, band_end - band_start + 1)
        result.append({
            **shelf,
            "bbox_pct": [
                round((x0 + run_start) / width * 100, 3),
                round(band_start / height * 100, 3),
                round((run_stop - run_start + 1) / width * 100, 3),
                round(line_height / height * 100, 3),
            ],
            "geometry_snapped": True,
        })
    return result


def run_two_pass(
    image_path: str | Path,
    *,
    model: str,
    domain: str = "render",
    first_pass: dict[str, Any] | None = None,
    crop_dir: str | Path | None = None,
    timeout: float = 240.0,
) -> dict[str, Any]:
    """Вернуть объединённое предсказание и трассу обоих проходов."""
    path = Path(image_path)
    with Image.open(path) as image:
        image = image.convert("RGB")
        image_width, image_height = image.size
    trace: dict[str, Any] = {"model": model, "domain": domain, "crops": []}
    if first_pass is None:
        first = analyze_structured(
            path, domain=domain, model=model, timeout=timeout
        )
        first_pass = first["result"]
        trace["first"] = first
    else:
        trace["first"] = None
    modules = list(first_pass.get("modules") or [])
    merged_modules = []
    crop_root = (
        Path(crop_dir) if crop_dir else
        Path(tempfile.gettempdir()) / "furniture_recognition_crops"
    )
    for index, module in enumerate(modules, start=1):
        bbox = module.get("bbox_pct")
        page_bbox = _page_bbox_pct(
            bbox, image_width, image_height
        )
        if page_bbox is None:
            merged_modules.append(dict(module))
            trace["crops"].append({
                "module_index": index,
                "status": "skipped_no_bbox",
            })
            continue
        crop_path = (
            crop_root / f"{path.stem}_module_{index}.jpg"
        )
        try:
            crop_file, crop_box, size = _crop_module(
                path, page_bbox, crop_path
            )
        except Exception as exc:  # noqa: BLE001 — отказ фрагмента не теряем
            merged_modules.append(dict(module))
            trace["crops"].append({
                "module_index": index,
                "status": "crop_error",
                "error": str(exc),
            })
            continue
        hint = (
            "Это увеличенный фрагмент одного корпуса. "
            f"Класс из первого прохода: {module.get('class')}. "
            f"Габариты первого прохода: {module.get('width_mm')}×"
            f"{module.get('height_mm')}×{module.get('depth_mm')} мм. "
            "Верни только внутреннее/внешнее наполнение фрагмента "
            "в формате JSON."
        )
        try:
            response = analyze_prompt(
                crop_file, MODULE_PROMPT + "\n\n" + hint,
                model=model, timeout=timeout,
            )
            fragment = response["parsed"]
            merged = _merge_module(
                module, fragment, crop_box, (image_width, image_height),
                image=image, domain=domain,
            )
            merged_modules.append(merged)
            trace["crops"].append({
                "module_index": index,
                "status": "ok",
                "bbox_pct": page_bbox,
                "crop_box_px": crop_box,
                "fragment": fragment,
                "usage": response.get("usage"),
            })
        except Exception as exc:  # noqa: BLE001 — откат на первый проход
            merged_modules.append(dict(module))
            trace["crops"].append({
                "module_index": index,
                "status": "error",
                "error": str(exc),
            })
    merged = dict(first_pass)
    merged["modules"] = merged_modules
    merged["recognizer"] = {
        "method": "two_pass",
        "model": model,
        "domain": domain,
    }
    trace["merged"] = merged
    return trace


def prompt_version() -> str:
    from app.services.recognition_cache import prompt_version as version

    return version(MODULE_PROMPT + build_prompt("render"))


__all__ = ["run_two_pass", "prompt_version"]
