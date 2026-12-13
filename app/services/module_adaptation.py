"""P1-06: параметрическая адаптация конструкции при изменении ширины."""

from __future__ import annotations

import math
from typing import Any

MAX_SINGLE_DOOR_MM = 1200
PARTITION_STEP_MM = 1200


def adapt_module(module: Any) -> list[str]:
    """Изменить зависимые параметры, не масштабируя всю конструкцию."""
    notes: list[str] = []
    width = float(getattr(module, "width", 0) or 0)
    if width <= 0:
        return notes
    module_type = str(getattr(module, "type", "") or "")
    if module_type not in {"lower_base", "upper_base", "penal", "wardrobe"}:
        return notes
    facades = getattr(module, "facades", None) or {}
    if isinstance(facades, dict) and int(facades.get("count") or 0) > 0:
        required = max(1, math.ceil(width / MAX_SINGLE_DOOR_MM))
        current = int(facades.get("count") or 0)
        if current < required:
            facades = dict(facades)
            facades["count"] = required
            module.facades = facades
            notes.append(
                f"ширина {width:.0f} мм: дверей {current} → {required}, требуется подтверждение"
            )
    if width > PARTITION_STEP_MM:
        required_partitions = max(1, math.ceil(width / PARTITION_STEP_MM) - 1)
        current_partitions = int(getattr(module, "partitions", 0) or 0)
        if current_partitions < required_partitions:
            module.partitions = required_partitions
            notes.append(
                f"ширина {width:.0f} мм: перегородок "
                f"{current_partitions} → {required_partitions}"
            )
    return notes
