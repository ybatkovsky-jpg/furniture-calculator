"""Определение типа входных данных для универсального распознавания.

Модуль не строит мебель и не считает стоимость: он выбирает стратегию
обработки. Ошибка классификации должна быть видна вызывающему коду.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


class InputType(StrEnum):
    PHOTO = "photo"
    RENDER = "render"
    TECHNICAL_DRAWING = "technical_drawing"
    DESIGN_PROJECT = "design_project"
    STRUCTURED_DETAILS = "structured_details"
    CAD_PROJECT = "cad_project"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Detection:
    input_type: InputType
    confidence: float
    evidence: list[str] = field(default_factory=list)
    recommended_strategy: str = ""

    def as_dict(self) -> dict:
        return {
            "input_type": self.input_type.value,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence,
            "recommended_strategy": self.recommended_strategy,
        }


def _image_stats(path: Path) -> dict[str, float]:
    with Image.open(path) as raw:
        image = raw.convert("RGB")
        image.thumbnail((800, 800))
        arr = np.asarray(image, dtype=np.float32)
        hsv = np.asarray(image.convert("HSV"), dtype=np.float32)
        gray = np.asarray(image.convert("L"), dtype=np.float32)
    flat = arr.reshape(-1, 3)
    saturation = hsv[:, :, 1].mean() / 255
    white_ratio = float((flat.min(axis=1) > 232).mean())
    color_ratio = float((flat.max(axis=1) - flat.min(axis=1) > 28).mean())
    dark_ratio = float((gray < 65).mean())
    # Высокочастотный шум: разница с размытой версией.
    blur = np.asarray(image.convert("L").filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32)
    noise = float(np.abs(gray - blur).mean())
    return {
        "white_ratio": white_ratio,
        "color_ratio": color_ratio,
        "dark_ratio": dark_ratio,
        "saturation": float(saturation),
        "noise": noise,
        "width": float(image.width),
        "height": float(image.height),
    }


def detect_input(source: str | Path) -> Detection:
    """Классифицировать входной файл по расширению и статистике изображения."""
    path = Path(source)
    suffix = path.suffix.casefold()
    if suffix == ".sto":
        return Detection(InputType.CAD_PROJECT, 1.0, ["PRO100 .sto"], "PRO100 import adapter")
    if suffix in {".txt", ".csv"}:
        text = path.read_text(encoding="utf-8", errors="replace")[:5000].casefold()
        numeric_rows = 0
        for line in text.splitlines():
            fields = [part for part in line.split("\t") if part.strip()]
            if len(fields) >= 5 and sum(any(ch.isdigit() for ch in part) for part in fields[:4]) >= 3:
                numeric_rows += 1
        if numeric_rows >= 1 or any(token in text for token in ("материал", "толщина", "количество", "деталь", "лдсп", "мдф", "двп")):
            return Detection(InputType.STRUCTURED_DETAILS, 0.9, ["табличная деталировка"], "details parser")
        return Detection(InputType.UNKNOWN, 0.4, ["текст без признаков деталировки"], "manual review")
    if suffix == ".pdf":
        # PDF может быть дизайн-проектом или альбомом чертежей; тип уточняется
        # по странице после рендера.
        return Detection(InputType.DESIGN_PROJECT, 0.55, ["PDF: возможен альбом/дизайн-проект"], "page-by-page router")
    if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        return Detection(InputType.UNKNOWN, 0.2, [f"неизвестное расширение {suffix}"], "manual review")

    stats = _image_stats(path)
    evidence = [
        f"белый фон {stats['white_ratio']:.0%}",
        f"тёмные пиксели {stats['dark_ratio']:.0%}",
        f"насыщенность {stats['saturation']:.2f}",
    ]
    if (
        stats["white_ratio"] >= 0.55
        and stats["saturation"] <= 0.16
        and stats["color_ratio"] <= 0.08
        and stats["dark_ratio"] <= 0.30
    ):
        return Detection(InputType.TECHNICAL_DRAWING, 0.75, evidence, "drawing strategy: dimension chain + bbox")
    if stats["saturation"] >= 0.16 and stats["color_ratio"] >= 0.12:
        strategy = "render/photo strategy: composition -> zones -> modules; no dimension chain"
        return Detection(InputType.RENDER if stats["noise"] <= 9.0 else InputType.PHOTO, 0.65, evidence, strategy)
    if stats["white_ratio"] >= 0.45 and stats["dark_ratio"] <= 0.20:
        return Detection(InputType.DESIGN_PROJECT, 0.6, evidence, "layout/design strategy")
    if stats["saturation"] >= 0.10:
        return Detection(InputType.PHOTO, 0.6, evidence, "photo strategy without dimension chain")
    return Detection(InputType.UNKNOWN, 0.35, evidence, "manual review")
