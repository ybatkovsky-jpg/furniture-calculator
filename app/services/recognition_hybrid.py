"""Совместимый фасад для адаптивного геометрического уточнения.

Фиксированные цвета контрольных листов удалены: см.
`app.services.recognition_adaptive`.
"""

from __future__ import annotations

from app.services.recognition_adaptive import (
    learn_palette,
    refine_prediction,
)

__all__ = ["learn_palette", "refine_prediction"]
