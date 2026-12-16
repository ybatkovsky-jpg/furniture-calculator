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
        # Неполный bbox нельзя сравнивать «по X»: это удаляло бы разные
        # изделия в одной колонке. Без полного bbox дубль не подтверждаем.
        return 0.0
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union > 0 else 0.0


def deduplicate_modules(
    modules: list[RecognizedModule],
    threshold: float = 0.8,
    trace: Any = None,
) -> list[RecognizedModule]:
    """Схлопнуть одинаковые модули с совпадающим bbox."""
    result: list[RecognizedModule] = []
    for module in modules:
        duplicate = None
        for kept in result:
            kept_object = kept.physical_object_id
            module_object = module.physical_object_id
            if kept_object and module_object:
                if kept_object == module_object:
                    # Явная идентичность объекта: страница/проекция не важны.
                    duplicate = kept
                    break
                continue
            if kept.type != module.type:
                continue
            if str(kept.element_kind) != str(module.element_kind):
                continue
            if kept.page_id and module.page_id and kept.page_id != module.page_id:
                continue
            if abs(kept.width - module.width) > 2 or abs(kept.height - module.height) > 2:
                continue
            if _iou(kept.bbox or {}, module.bbox or {}) >= threshold:
                duplicate = kept
                break
        if duplicate is None:
            result.append(module)
        else:
            if trace is not None:
                try:
                    trace.exclude(
                        "deduplicate_modules",
                        "совпадает bbox/тип/размеры с уже оставленным модулем — "
                        "повтор проекции, количество не суммировано",
                        module,
                    )
                except Exception as exc:  # noqa: BLE001
                    import logging

                    logging.getLogger(__name__).warning(
                        "Не удалось записать дубль трассы: %s", exc
                    )
            # Это повторное изображение того же изделия, а не второе изделие:
            # quantity НЕ увеличиваем.
            duplicate.needs_confirmation = True
            duplicate.assumptions = list(
                dict.fromkeys(
                    list(duplicate.assumptions)
                    + list(module.assumptions)
                    + ["дубль проекции: количество не суммировано"]
                )
            )
    return result
