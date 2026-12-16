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
            int(round(sx)), int(round(sy)),
            int(round(sx + sw)), int(round(sy + sh)),
        )).save(target)
    return target


def analyze_view(
    image_path: str | Path,
    scope_bbox_px: list[float],
    *,
    crop_path: str | Path,
    domain: str = "drawing",
    model: str | None = None,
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
    return {
        **response,
        "result": result,
        "view_scope_bbox_px": scope_bbox_px,
        "view_crop": str(crop),
    }


__all__ = [
    "analyze_view",
    "crop_view",
    "map_prediction_to_page",
]
