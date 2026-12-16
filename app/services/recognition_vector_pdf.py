"""Прямое извлечение линий, текста и размерных цепочек из PDF-вектора.

Работает без рендера всего листа в изображение: PyMuPDF отдаёт
векторные сегменты и текстовые span'ы с координатами.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import fitz

NUMBER_RE = re.compile(r"^\d[\d\s.,]*$")


def _number(text: str) -> float | None:
    cleaned = text.replace(" ", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _chain_groups(numbers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    horizontal_numbers = [
        item for item in numbers
        if abs((item.get("direction") or [1, 0])[1]) < 0.25
    ]
    vertical_numbers = [
        item for item in numbers
        if abs((item.get("direction") or [1, 0])[1]) >= 0.75
    ]
    groups: list[list[dict[str, Any]]] = []
    for number in sorted(
        horizontal_numbers,
        key=lambda item: (item["bbox"][1], item["bbox"][0]),
    ):
        center_y = (number["bbox"][1] + number["bbox"][3]) / 2
        placed = False
        for group in groups:
            reference_y = sum(
                (item["bbox"][1] + item["bbox"][3]) / 2
                for item in group
            ) / len(group)
            if abs(reference_y - center_y) <= 5.0:
                group.append(number)
                placed = True
                break
        if not placed:
            groups.append([number])
    chains = []
    for group in groups:
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda item: item["bbox"][0])
        chains.append({
            "orientation": "horizontal",
            "y_center": round(
                sum((n["bbox"][1] + n["bbox"][3]) / 2 for n in ordered)
                / len(ordered), 2,
            ),
            "values": [n["value"] for n in ordered],
            "texts": [n["text"] for n in ordered],
            "sum": round(sum(n["value"] for n in ordered), 2),
            "bbox_union": [
                min(n["bbox"][0] for n in ordered),
                min(n["bbox"][1] for n in ordered),
                max(n["bbox"][2] for n in ordered),
                max(n["bbox"][3] for n in ordered),
            ],
        })
    # Вертикальные цепочки — группы с близким x и разными y.
    vertical_groups: list[list[dict[str, Any]]] = []
    for number in sorted(
        vertical_numbers,
        key=lambda item: (item["bbox"][0], item["bbox"][1]),
    ):
        center_x = (number["bbox"][0] + number["bbox"][2]) / 2
        placed = False
        for group in vertical_groups:
            reference_x = sum(
                (item["bbox"][0] + item["bbox"][2]) / 2
                for item in group
            ) / len(group)
            if abs(reference_x - center_x) <= 5.0:
                group.append(number)
                placed = True
                break
        if not placed:
            vertical_groups.append([number])
    for group in vertical_groups:
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda item: item["bbox"][1])
        chains.append({
            "orientation": "vertical",
            "x_center": round(
                sum((n["bbox"][0] + n["bbox"][2]) / 2 for n in ordered)
                / len(ordered), 2,
            ),
            "values": [n["value"] for n in ordered],
            "texts": [n["text"] for n in ordered],
            "sum": round(sum(n["value"] for n in ordered), 2),
            "bbox_union": [
                min(n["bbox"][0] for n in ordered),
                min(n["bbox"][1] for n in ordered),
                max(n["bbox"][2] for n in ordered),
                max(n["bbox"][3] for n in ordered),
            ],
        })
    return chains


def extract_vector_page(
    pdf_path: str | Path, page_index: int
) -> dict[str, Any]:
    document = fitz.open(str(pdf_path))
    try:
        page = document[page_index]
        drawings = page.get_drawings()
        lines: list[dict[str, Any]] = []
        rectangles: list[dict[str, Any]] = []
        curves = 0
        for drawing in drawings:
            has_rectangle = any(
                item[0] == "re" for item in drawing.get("items") or []
            )
            drawing_rect = drawing.get("rect")
            if drawing_rect is not None:
                width_pt = max(0.0, float(drawing_rect.width))
                height_pt = max(0.0, float(drawing_rect.height))
                if width_pt > 0.5 and height_pt > 0.5:
                    rectangles.append({
                        "bbox": [
                            round(float(drawing_rect.x0), 2),
                            round(float(drawing_rect.y0), 2),
                            round(float(drawing_rect.x1), 2),
                            round(float(drawing_rect.y1), 2),
                        ],
                        "width_pt": round(width_pt, 2),
                        "height_pt": round(height_pt, 2),
                        "area_pt2": round(width_pt * height_pt, 2),
                        "kind": (
                            "filled_rect" if drawing.get("fill") is not None
                            else "outline_rect"
                        ),
                        "has_rectangle_item": has_rectangle,
                        "fill": list(drawing.get("fill") or []),
                        "stroke": list(drawing.get("color") or []),
                        "stroke_width": drawing.get("width"),
                        "item_count": len(drawing.get("items") or []),
                    })
            for item in drawing.get("items") or []:
                kind = item[0]
                if kind == "l":
                    p1, p2 = item[1], item[2]
                    dx, dy = p2.x - p1.x, p2.y - p1.y
                    length = (dx * dx + dy * dy) ** 0.5
                    orientation = (
                        "horizontal" if abs(dy) <= 1.0
                        else "vertical" if abs(dx) <= 1.0
                        else "diagonal"
                    )
                    lines.append({
                        "orientation": orientation,
                        "length_pt": round(length, 2),
                        "start": [round(p1.x, 2), round(p1.y, 2)],
                        "end": [round(p2.x, 2), round(p2.y, 2)],
                    })
                elif kind == "c":
                    curves += 1
        text_dict = page.get_text("dict")
        spans: list[dict[str, Any]] = []
        numbers: list[dict[str, Any]] = []
        for block in text_dict.get("blocks") or []:
            for line in block.get("lines") or []:
                direction = list(line.get("dir") or (1.0, 0.0))
                for span in line.get("spans") or []:
                    text = str(span.get("text") or "").strip()
                    if not text:
                        continue
                    bbox = [round(float(value), 2) for value in span["bbox"]]
                    spans.append({
                        "text": text, "bbox": bbox,
                        "font": span.get("font"),
                        "size": span.get("size"),
                        "direction": [round(float(v), 3) for v in direction],
                    })
                    if NUMBER_RE.fullmatch(text):
                        value = _number(text)
                        if value is not None and 10 <= value <= 20000:
                            numbers.append({
                                "text": text, "value": value, "bbox": bbox,
                                "direction": [round(float(v), 3) for v in direction],
                            })
        chains = _chain_groups(numbers)
        return {
            "page_index": page_index,
            "page_size_pt": [round(page.rect.width, 2), round(page.rect.height, 2)],
            "drawing_paths": len(drawings),
            "line_count": len(lines),
            "rectangle_count": len(rectangles),
            "rectangles": sorted(
                rectangles,
                key=lambda item: item["area_pt2"],
                reverse=True,
            )[:500],
            "horizontal_lines": sum(
                1 for line in lines if line["orientation"] == "horizontal"
            ),
            "vertical_lines": sum(
                1 for line in lines if line["orientation"] == "vertical"
            ),
            "diagonal_lines": sum(
                1 for line in lines if line["orientation"] == "diagonal"
            ),
            "curves": curves,
            "lines": sorted(
                lines,
                key=lambda item: item["length_pt"],
                reverse=True,
            )[:4000],
            "text_span_count": len(spans),
            "dimension_numbers": numbers,
            "dimension_chains": chains,
            "text_spans": spans,
        }
    finally:
        document.close()


__all__ = ["extract_vector_page"]
