"""Дедупликация модулей, повторно видимых на проекциях/страницах."""

from __future__ import annotations

from typing import Any

from app.services.image_analyzer import RecognizedModule


def _iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    if not a or not b:
        return 0.0
    ax, ay = float(a.get("x") or 0), float(a.get("y") or 0)
    aw, ah = float(a.get("w") or 0), float(a.get("h") or 0)
    bx, by = float(b.get("x") or 0), float(b.get("y") or 0)
    bw, bh = float(b.get("w") or 0), float(b.get("h") or 0)
    if min(aw, ah, bw, bh) <= 0:
        # y/h неизвестны: сравниваем только X-перекрытие.
        overlap = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
        return overlap / max(aw, bw, 1.0)
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union > 0 else 0.0


def deduplicate_modules(
    modules: list[RecognizedModule], threshold: float = 0.8
) -> list[RecognizedModule]:
    """Схлопнуть одинаковые модули с совпадающим bbox."""
    result: list[RecognizedModule] = []
    for module in modules:
        duplicate = None
        for kept in result:
            if kept.type != module.type:
                continue
            if abs(kept.width - module.width) > 2 or abs(kept.height - module.height) > 2:
                continue
            # Один и тот же элемент на двух проекциях: совпадают X и ширина,
            # но Y отличается (вид сбоку/спереди). Это дубль, а не два модуля.
            same_column = (
                kept.bbox
                and module.bbox
                and abs(float(kept.bbox.get("x") or 0) - float(module.bbox.get("x") or 0)) <= 2
                and abs(float(kept.bbox.get("w") or 0) - float(module.bbox.get("w") or 0)) <= 2
            )
            if same_column or _iou(kept.bbox or {}, module.bbox or {}) >= threshold:
                duplicate = kept
                break
        if duplicate is None:
            result.append(module)
        else:
            duplicate.quantity += module.quantity
            duplicate.needs_confirmation = True
            duplicate.assumptions = list(
                dict.fromkeys(
                    list(duplicate.assumptions)
                    + list(module.assumptions)
                    + ["дубль проекции схлопнут"]
                )
            )
    return result
