"""Векторный текст и размеры из PDF, дедупликация проекций (P1).

Чертежи часто приходят PDF-альбомом: часть размеров — настоящий векторный
текст, а не картинка. Читать его дешевле и точнее, чем просить VLM угадать
число. Модуль:

* извлекает текст каждой страницы (`page.get_text`);
* находит размерные цепочки вида `600×560×820`, `3000x600`, `4860 мм`;
* группирует страницы с одинаковым набором размеров — это виды одной и той же
  мебели, их нельзя складывать как разные изделия;
* возвращает сводку для манифеста проекта (без записи ПДн).

Модуль ничего не решает за распознавание: он даёт факты (текст, размеры,
группы), а решение о составе остаётся за конвейером и менеджером.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DIMENSION_RE = re.compile(
    r"(?<![\d.])(\d{2,4})\s*[x×х*]\s*(\d{2,4})(?:\s*[x×х*]\s*(\d{2,4}))?(?![\d.])",
    re.IGNORECASE,
)
MM_RE = re.compile(r"(?<![\d.])(\d{3,4})\s*мм(?![\w])", re.IGNORECASE)

MIN_DIM_MM = 50
MAX_DIM_MM = 6000


@dataclass(frozen=True)
class PdfPageText:
    page_index: int
    text: str
    dimensions: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "page_index": self.page_index,
            "characters": len(self.text),
            "dimensions": list(self.dimensions),
        }


@dataclass(frozen=True)
class PdfTextReport:
    pages: tuple[PdfPageText, ...]
    dimension_groups: tuple[tuple[int, ...], ...]

    @property
    def pages_with_text(self) -> int:
        return sum(1 for page in self.pages if page.text.strip())

    @property
    def dimensions(self) -> list[str]:
        seen: list[str] = []
        for page in self.pages:
            for dimension in page.dimensions:
                if dimension not in seen:
                    seen.append(dimension)
        return seen

    def as_dict(self) -> dict[str, Any]:
        return {
            "page_count": len(self.pages),
            "pages_with_text": self.pages_with_text,
            "pages": [page.as_dict() for page in self.pages],
            "dimensions": self.dimensions,
            "duplicate_view_groups": [list(group) for group in self.dimension_groups],
        }


def _valid(dimensions: tuple[str, ...]) -> bool:
    for value in dimensions:
        number = int(value)
        if number < MIN_DIM_MM or number > MAX_DIM_MM:
            return False
    return True


def extract_dimensions(text: str) -> list[str]:
    """Размерные цепочки в нормализованном виде, без мусорных чисел."""
    found: list[str] = []
    for match in DIMENSION_RE.finditer(text or ""):
        values = [group for group in match.groups() if group]
        if not _valid(tuple(values)):
            continue
        normalized = "×".join(values)
        if normalized not in found:
            found.append(normalized)
    for match in MM_RE.finditer(text or ""):
        value = match.group(1)
        if _valid((value,)):
            normalized = f"{value} мм"
            if normalized not in found:
                found.append(normalized)
    return found


def read_page_texts(path: Path, *, max_pages: int = 100) -> list[PdfPageText]:
    import pymupdf as fitz

    pages: list[PdfPageText] = []
    document = fitz.open(str(path))
    try:
        for index in range(min(document.page_count, max_pages)):
            text = document[index].get_text("text") or ""
            pages.append(
                PdfPageText(
                    page_index=index,
                    text=text,
                    dimensions=tuple(extract_dimensions(text)),
                )
            )
    finally:
        document.close()
    return pages


def group_duplicate_views(
    pages: list[PdfPageText],
    *,
    min_shared_dimensions: int = 2,
) -> list[tuple[int, ...]]:
    """Сгруппировать страницы с общим набором размеров (виды одной мебели).

    Две страницы считаются одной проекцией, если у них совпадает не меньше
    `min_shared_dimensions` размерных цепочек. Одиночные страницы не попадают
    в результат.
    """
    groups: list[list[int]] = []
    used: set[int] = set()
    for left_index, left in enumerate(pages):
        if left_index in used or not left.dimensions:
            continue
        group = [left.page_index]
        for right_index in range(left_index + 1, len(pages)):
            right = pages[right_index]
            if right_index in used or not right.dimensions:
                continue
            shared = set(left.dimensions) & set(right.dimensions)
            # Если у страниц мало размеров, требуем совпадения всех; иначе —
            # не меньше min_shared_dimensions. Это не даёт склеить разные
            # изделия по одному случайному числу.
            threshold = min(
                min_shared_dimensions,
                len(left.dimensions),
                len(right.dimensions),
            )
            if len(shared) >= max(1, threshold):
                group.append(right.page_index)
                used.add(right_index)
        if len(group) > 1:
            used.add(left_index)
            groups.append(sorted(group))
    return [tuple(group) for group in groups]


def read_pdf_text(path: Path, *, max_pages: int = 100) -> PdfTextReport:
    pages = read_page_texts(path, max_pages=max_pages)
    return PdfTextReport(pages=tuple(pages), dimension_groups=tuple(group_duplicate_views(pages)))


def summarize_pdf_text(path: Path, *, max_pages: int = 100) -> dict[str, Any]:
    """Краткая сводка для манифеста проекта."""
    report = read_pdf_text(path, max_pages=max_pages)
    data = report.as_dict()
    data.pop("pages", None)
    return data
