"""Распознавание отдельной проекции чертежа по bbox-области.

Реальные многоракурсные листы часто содержат несколько фронтальных
проекций. Если область проекции известна (например, из Web-разметки),
вырезаем её, распознаём отдельно и переводим координаты обратно в
систему исходного листа.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from PIL import Image

from app.services.recognition_engine import analyze_structured

VIEW_RESERVE_MODEL = "google/gemini-3.1-flash-lite"


def map_prediction_to_page(
    prediction: dict[str, Any],
    scope_bbox_px: list[float],
    page_size: tuple[int, int],
) -> dict[str, Any]:
    sx, sy, sw, sh = (float(value) for value in scope_bbox_px)
    page_w, page_h = page_size

    def remap(value: Any) -> Any:
        if isinstance(value, list):
            return [remap(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key == "bbox_pct" and isinstance(item, (list, tuple)) and len(item) == 4:
                x, y, w, h = (float(v) for v in item)
                result[key] = [
                    round((sx + x / 100 * sw) / page_w * 100, 3),
                    round((sy + y / 100 * sh) / page_h * 100, 3),
                    round(w / 100 * sw / page_w * 100, 3),
                    round(h / 100 * sh / page_h * 100, 3),
                ]
            else:
                result[key] = remap(item)
        return result

    return remap(copy.deepcopy(prediction))


def _drop_noise_drawers(result: dict[str, Any]) -> None:
    """Убрать линии/щели, которые VLM иногда называет ящиком."""
    for module in result.get("modules") or []:
        if not isinstance(module, dict):
            continue
        module_bbox = module.get("bbox_pct") or [0, 0, 0, 0]
        module_h = float(module_bbox[3])
        module_w = float(module_bbox[2])
        cleaned = []
        for drawer in module.get("drawers") or []:
            if not isinstance(drawer, dict):
                continue
            bbox = drawer.get("bbox_pct") or [0, 0, 0, 0]
            if (
                float(bbox[2]) >= module_w * 0.20
                and float(bbox[3]) >= module_h * 0.06
            ):
                cleaned.append(drawer)
        if module.get("drawers") is not None:
            module["drawers"] = cleaned


def crop_view(
    image_path: str | Path,
    scope_bbox_px: list[float],
    output_path: str | Path,
) -> Path:
    sx, sy, sw, sh = (float(value) for value in scope_bbox_px)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(image_path) as image:
        image.crop((
            round(sx), round(sy),
            round(sx + sw), round(sy + sh),
        )).save(target)
    return target


def analyze_view(
    image_path: str | Path,
    scope_bbox_px: list[float],
    *,
    crop_path: str | Path,
    domain: str = "drawing",
    model: str | None = None,
    reserve_model: str | None = VIEW_RESERVE_MODEL,
) -> dict[str, Any]:
    source = Path(image_path)
    with Image.open(source) as image:
        page_size = image.size
    crop = crop_view(source, scope_bbox_px, crop_path)
    response = analyze_structured(
        crop, domain=domain, model=model
    )
    result = map_prediction_to_page(
        response.get("result") or {},
        scope_bbox_px,
        page_size,
    )
    _drop_noise_drawers(result)
    reserve_used = False
    modules = result.get("modules") or []
    primary_drawers = sum(
        len(module.get("drawers") or [])
        for module in modules
        if isinstance(module, dict)
    )
    if reserve_model and primary_drawers == 0 and len(modules) == 1:
        reserve_response = analyze_structured(
            crop, domain=domain, model=reserve_model
        )
        reserve_result = map_prediction_to_page(
            reserve_response.get("result") or {},
            scope_bbox_px,
            page_size,
        )
        reserve_modules = reserve_result.get("modules") or []
        if len(reserve_modules) == 1:
            module = modules[0]
            module_bbox = module.get("bbox_pct") or [0, 0, 0, 0]
            drawers = [
                drawer for drawer in (
                    reserve_modules[0].get("drawers") or []
                )
                if isinstance(drawer, dict)
                and float((drawer.get("bbox_pct") or [0, 0, 0, 0])[3])
                <= float(module_bbox[3]) * 0.35
                and float((drawer.get("bbox_pct") or [0, 0, 0, 0])[2])
                >= float(module_bbox[2]) * 0.50
                and float((drawer.get("bbox_pct") or [0, 0, 0, 0])[1])
                + float((drawer.get("bbox_pct") or [0, 0, 0, 0])[3])
                >= float(module_bbox[1]) + float(module_bbox[3]) * 0.55
            ]
            if drawers:
                module["drawers"] = drawers
                reserve_used = True
    return {
        **response,
        "result": result,
        "view_scope_bbox_px": scope_bbox_px,
        "view_crop": str(crop),
        "view_reserve_used": reserve_used,
    }


__all__ = [
    "analyze_view",
    "crop_view",
    "map_prediction_to_page",
]
