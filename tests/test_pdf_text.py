"""Векторный текст PDF: размеры, группы проекций и манифест импорта."""

from __future__ import annotations

import asyncio
from pathlib import Path

import fitz
import pytest

from app.services.importing import ProjectImportService
from app.services.pdf_text import (
    extract_dimensions,
    group_duplicate_views,
    read_page_texts,
    read_pdf_text,
)


def _pdf(path: Path, texts: list[str]) -> Path:
    document = fitz.open()
    for text in texts:
        page = document.new_page(width=595, height=842)
        if text:
            page.insert_text((72, 72), text)
    document.save(path)
    document.close()
    return path


def test_extract_dimensions_normalizes_forms() -> None:
    text = "Шкаф 600×560×820; кухня 3000x600; разворот 4860 мм; мусор 12×34"
    dimensions = extract_dimensions(text)

    assert "600×560×820" in dimensions
    assert "3000×600" in dimensions
    assert "4860 мм" in dimensions
    assert "12×34" not in dimensions


def test_extract_dimensions_ignores_far_numbers() -> None:
    dimensions = extract_dimensions("лист 2800×2070, деталь 9000×100")
    assert "9000×100" not in dimensions
    assert "2800×2070" in dimensions  # формат листа — тоже валидная цепочка


def test_group_duplicate_views_by_shared_dimensions(tmp_path: Path) -> None:
    pages = read_page_texts(
        _pdf(
            tmp_path / "_pdf_text_groups.pdf",
            [
                "Кухня 3000×600 и 600×560×820",
                "Вид сбоку: 3000×600, 600×560×820",
                "Шкаф 1200×600×2400",
            ],
        )
    )
    groups = group_duplicate_views(pages)

    assert groups and groups[0] == (0, 1)
    assert all(2 not in group for group in groups)


def test_read_pdf_text_reports_all_pages(tmp_path: Path) -> None:
    report = read_pdf_text(
        _pdf(tmp_path / "_pdf_text_report.pdf", ["600×560×820", "", "3000×600"])
    )

    assert len(report.pages) == 3
    assert report.pages_with_text == 2
    assert report.dimensions == ["600×560×820", "3000×600"]
    assert report.as_dict()["page_count"] == 3


def test_pdf_import_stores_vector_dimensions_and_view_groups(tmp_path) -> None:
    source = _pdf(
        tmp_path / "album.pdf",
        ["Фасад 600×560×820", "Вид 2: 600×560×820", "Другой шкаф 1200×600×2400"],
    )
    project = asyncio.run(
        ProjectImportService(tmp_path / "projects").import_project(source)
    )

    assert project.metadata["vector_text_pages"] == 3
    assert "600×560×820" in project.metadata["dimensions_found"]
    assert project.metadata["duplicate_view_groups"] == [[0, 1]]


def test_pdf_without_text_warns(tmp_path) -> None:
    source = tmp_path / "scan.pdf"
    document = fitz.open()
    document.new_page(width=595, height=842)
    document.save(source)
    document.close()

    project = asyncio.run(
        ProjectImportService(tmp_path / "projects").import_project(source)
    )

    assert project.metadata["vector_text_pages"] == 0
    assert any("векторного текста" in warning for warning in project.warnings)
