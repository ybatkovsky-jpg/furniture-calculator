"""Прямое векторное извлечение: прямоугольники, линии, размерные числа."""

from __future__ import annotations

import fitz

from app.services.recognition_vector_pdf import extract_vector_page


def test_vector_page_extracts_rectangles_lines_and_numbers(tmp_path) -> None:
    pdf_path = tmp_path / "vector.pdf"
    document = fitz.open()
    page = document.new_page(width=400, height=300)
    page.draw_rect(
        fitz.Rect(50, 50, 150, 150),
        color=(0.1, 0.1, 0.1),
        fill=(0.9, 0.9, 0.9),
    )
    page.draw_line(
        fitz.Point(50, 170), fitz.Point(350, 170),
        color=(0.1, 0.1, 0.1),
    )
    page.insert_text((150, 190), "600", fontsize=14)
    document.save(pdf_path)
    document.close()

    data = extract_vector_page(pdf_path, 0)
    assert data["line_count"] >= 1
    assert data["rectangle_count"] >= 1
    assert any(
        item["area_pt2"] >= 9000
        for item in data["rectangles"]
    )
    assert any(
        item["value"] == 600
        for item in data["dimension_numbers"]
    )
