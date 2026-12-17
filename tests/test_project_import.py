"""Единый импорт проекта: изображения, PDF, выгрузка ПРО100 (этап 1)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import fitz
import pytest
from PIL import Image

from app.services.importing import (
    ImportValidationError,
    ProjectImportService,
    UnsupportedSourceError,
    parse_details_line,
    safe_filename,
)
from app.services.importing.base import content_id
from app.services.importing import pro100_importer


def run(coro):
    return asyncio.run(coro)


def _png(path: Path, size: tuple[int, int] = (120, 80)) -> Path:
    Image.new("RGB", size, "white").save(path)
    return path


def _pdf(path: Path, pages: int = 2) -> Path:
    document = fitz.open()
    for index in range(pages):
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 72), f"page {index + 1}")
    document.save(path)
    document.close()
    return path


def test_image_project_is_saved_with_stable_id(tmp_path: Path) -> None:
    source = _png(tmp_path / "план.png")
    service = ProjectImportService(tmp_path / "projects")

    project = run(service.import_project(source))

    assert project.source_type == "image"
    assert project.original_filename == "план.png"
    assert len(project.pages) == 1
    assert Path(project.pages[0].image_path).is_file()
    assert project.pages[0].width_px == 120
    assert project.pages[0].height_px == 80
    assert (tmp_path / "projects" / project.project_id / "project.json").is_file()


def test_reimport_returns_same_project_without_copy(tmp_path: Path) -> None:
    source = _png(tmp_path / "план.png")
    service = ProjectImportService(tmp_path / "projects")

    first = run(service.import_project(source))
    second = run(service.import_project(source))

    assert second.project_id == first.project_id
    assert second.is_duplicate is True
    stored = list((tmp_path / "projects" / first.project_id / "source").iterdir())
    assert len(stored) == 1


def test_duplicate_survives_new_service_instance(tmp_path: Path) -> None:
    source = _png(tmp_path / "план.png")
    first = run(ProjectImportService(tmp_path / "projects").import_project(source))

    second = run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert first.project_id == second.project_id
    assert second.is_duplicate is True


def test_pdf_is_split_into_pages(tmp_path: Path) -> None:
    source = _pdf(tmp_path / "альбом.pdf", pages=2)
    service = ProjectImportService(tmp_path / "projects")
    project = run(service.import_project(source))

    assert project.source_type == "pdf"
    assert project.metadata["page_count"] == 2
    assert len(project.pages) == 2
    # Рендер ленивый: на импорте есть только метаданные страниц.
    assert all(page.image_path is None for page in project.pages)
    assert 200 <= project.pages[0].width_mm <= 220

    page = service.ensure_page_image(project.project_id, 0)
    assert page.image_path and Path(page.image_path).is_file()
    assert page.width_px and page.height_px
    # Повторный запрос не рендерит заново и не теряет путь.
    assert service.ensure_page_image(project.project_id, 0).image_path == page.image_path


def test_pdf_over_page_limit_is_rejected(tmp_path: Path) -> None:
    """SEC-09: предел страниц применяется, а не просто объявлен."""
    from app.services.importing.pdf_importer import MAX_RENDERED_PAGES

    source = _pdf(tmp_path / "огромный.pdf", pages=MAX_RENDERED_PAGES + 1)

    with pytest.raises(ImportValidationError) as error:
        run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert "лимита" in str(error.value)


def test_corrupt_pdf_has_readable_error(tmp_path: Path) -> None:
    source = tmp_path / "битый.pdf"
    source.write_bytes(b"not a pdf at all")

    with pytest.raises(ImportValidationError) as error:
        run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert "PDF" in str(error.value)


def test_corrupt_image_has_readable_error(tmp_path: Path) -> None:
    source = tmp_path / "битый.png"
    source.write_bytes(b"not an image")

    with pytest.raises(ImportValidationError) as error:
        run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert "изображение" in str(error.value).lower()


def test_encrypted_pdf_is_rejected(tmp_path: Path) -> None:
    document = fitz.open()
    document.new_page(width=595, height=842)
    source = tmp_path / "закрытый.pdf"
    document.save(
        source,
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="user",
    )
    document.close()

    with pytest.raises(ImportValidationError) as error:
        run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert "парол" in str(error.value).lower()


def test_unsupported_format_message_lists_supported_sources(tmp_path: Path) -> None:
    source = tmp_path / "смета.txt"
    source.write_text("не проект", encoding="utf-8")

    with pytest.raises(UnsupportedSourceError) as error:
        run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert "PDF" in str(error.value)
    assert "ПРО100" in str(error.value)


def test_pro100_export_directory_parses_details(tmp_path: Path) -> None:
    export = tmp_path / "Кухня"
    export.mkdir()
    (export / "details.txt").write_text(
        "\t600\t720\t16\t2\tЦвета\\Белый\n"
        "\t400\t500\t16\t1\tЦвета\\Серый\n"
        "ЛДСП\t390\t269\t16\t2\tЦвета\\Белый\n",
        encoding="utf-8",
    )
    (export / "estimate.txt").write_text("итого", encoding="utf-8")

    project = run(ProjectImportService(tmp_path / "projects").import_project(export))

    assert project.source_type == "pro100"
    assert project.metadata["parsed"] is True
    assert project.metadata["details_count"] == 3
    assert project.metadata["panels_count"] == 3
    assert project.metadata["details_path"].endswith("details.json")
    assert "details" not in project.metadata
    assert project.load_details()[0]["width_mm"] == 600
    assert project.pages == []
    assert len(project.source_files) == 2


def test_pro100_sto_is_preserved_but_not_parsed(tmp_path: Path) -> None:
    source = tmp_path / "Проект.sto"
    source.write_bytes(b"pro100-binary")

    project = run(ProjectImportService(tmp_path / "projects").import_project(source))

    assert project.source_type == "pro100"
    assert project.metadata["parsed"] is False
    assert project.metadata["format"] == "pro100_sto"
    assert project.pages == []
    assert any(".sto" in warning for warning in project.warnings)
    assert Path(project.source_files[0]).read_bytes() == b"pro100-binary"


def test_pro100_sto_is_exported_and_parsed_automatically(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "Проект.sto"
    source.write_bytes(pro100_importer.STO_MAGIC + b"project-payload")
    calls: list[tuple[Path, Path]] = []

    def fake_export(sto: Path, out_dir: Path) -> dict:
        calls.append((sto, out_dir))
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "details.txt").write_text(
            "Полка\t400\t500\t16\t1\tЦвета\\Белый\n",
            encoding="utf-8",
        )
        (out_dir / "screenshot.png").write_bytes(b"png-preview")
        return {"status": "ok", "files": ["details.txt", "screenshot.png"]}

    monkeypatch.setattr(pro100_importer, "_export_sto_to_details", fake_export)
    project = run(
        ProjectImportService(tmp_path / "projects").import_project(source)
    )

    assert calls and calls[0][0] == source
    assert project.source_type == "pro100"
    assert project.metadata["parsed"] is True
    assert project.metadata["format"] == "pro100_export"
    assert project.metadata["source_format"] == "pro100_sto"
    assert project.metadata["details_count"] == 1
    assert project.metadata["panels_count"] == 1
    assert project.load_details()[0]["width_mm"] == 400
    assert len(project.source_files) == 3
    assert project.metadata["screenshot"]
    assert not any("не разобран" in warning for warning in project.warnings)


def test_pro100_sto_export_failure_falls_back_to_saved_project(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "Проект.sto"
    source.write_bytes(pro100_importer.STO_MAGIC + b"project-payload")

    monkeypatch.setattr(
        pro100_importer,
        "_export_sto_to_details",
        lambda sto, out_dir: {"status": "no_main_window"},
    )
    project = run(
        ProjectImportService(tmp_path / "projects").import_project(source)
    )

    assert project.metadata["parsed"] is False
    assert project.metadata["format"] == "pro100_sto"
    assert any(".sto" in warning for warning in project.warnings)
    assert Path(project.source_files[0]).read_bytes().startswith(
        pro100_importer.STO_MAGIC
    )


def test_pro100_screenshot_is_kept_with_project(tmp_path: Path) -> None:
    export = tmp_path / "Кухня"
    export.mkdir()
    (export / "details.txt").write_text(
        "Полка\t400\t500\t16\t1\tЦвета\\Белый\n", encoding="utf-8"
    )
    Image.new("RGB", (40, 30), "white").save(export / "screenshot.png")

    project = run(ProjectImportService(tmp_path / "projects").import_project(export))

    assert project.metadata["screenshot"] is not None
    assert Path(project.metadata["screenshot"]).name == "screenshot.png"
    assert any(Path(item).name == "screenshot.png" for item in project.source_files)


def test_parse_details_line_handles_depth_and_empty_cells() -> None:
    with_depth = parse_details_line(
        "Боковина\t600\t720\t560\t16\t2\tЦвета\\Белый"
    )
    assert with_depth is not None
    assert with_depth["depth_mm"] == 560
    assert with_depth["width_mm"] == 600
    assert with_depth["quantity"] == 2
    assert with_depth["material"] == "Цвета\\Белый"

    no_depth = parse_details_line("Полка\t400\t500\t16\t1\tЦвета\\Серый")
    assert no_depth is not None
    assert no_depth["depth_mm"] is None
    assert no_depth["is_panel"] is True


def test_parse_details_line_reads_fixed_columns_and_material_codes() -> None:
    """8 TAB-колонок: код материала не должен становиться количеством."""
    code_217 = parse_details_line("\t290\t   \t425\t   \t2\t1\t217")
    assert code_217 is not None
    assert code_217["width_mm"] == 290
    assert code_217["height_mm"] == 425
    assert code_217["thickness_mm"] == 2
    assert code_217["quantity"] == 1
    assert code_217["material"] == "217"
    assert code_217["is_panel"] is True
    assert code_217["layout"] == "pro100_8"

    code_00 = parse_details_line("\t1\t   \t1\t   \t8\t8\t00")
    assert code_00 is not None
    assert code_00["quantity"] == 8
    assert code_00["material"] == "00"

    named = parse_details_line(
        "Фасад\t448\t   \t899\t   \t19\t2\tЦвета\\Gamma_2\\N8.20.41"
    )
    assert named is not None
    assert named["width_mm"] == 448
    assert named["height_mm"] == 899
    assert named["thickness_mm"] == 19
    assert named["quantity"] == 2
    assert named["material"] == "Цвета\\Gamma_2\\N8.20.41"


def test_parse_details_line_does_not_force_quantity_to_one() -> None:
    zero = parse_details_line("\t100\t   \t200\t   \t16\t0\tЦвета\\Белый")
    assert zero is not None
    assert zero["quantity"] == 0
    assert zero["quantity_valid"] is True
    assert zero["is_panel"] is False

    missing = parse_details_line("\t100\t   \t200\t   \t16\t\tЦвета\\Белый")
    assert missing is not None
    assert missing["quantity"] == 0
    assert missing["quantity_valid"] is False
    assert missing["is_panel"] is False


def test_parse_details_line_rejects_nan_infinity_and_fractional_pieces() -> None:
    nan = parse_details_line("\t100\t   \t200\t   \t16\tnan\tЦвета\\Белый")
    assert nan is not None
    assert nan["quantity_valid"] is False
    assert nan["quantity"] == 0
    assert nan["is_panel"] is False

    infinity = parse_details_line("\t100\t   \t200\t   \t16\tinf\tЦвета\\Белый")
    assert infinity is not None
    assert infinity["quantity_valid"] is False
    assert infinity["is_panel"] is False

    fractional = parse_details_line("\t100\t   \t200\t   \t16\t2.5\tЦвета\\Белый")
    assert fractional is not None
    assert fractional["quantity_fractional"] is True
    assert fractional["quantity_valid"] is False
    assert fractional["quantity"] == 0
    assert fractional["is_panel"] is False

    bad_size = parse_details_line("\tinf\t   \t200\t   \t16\t2\tЦвета\\Белый")
    assert bad_size is None


def test_safe_filename_strips_directories() -> None:
    assert safe_filename("../../секрет.png") == "секрет.png"
    assert safe_filename("") == "source"
    assert safe_filename("CON") == "_CON"


def test_content_id_is_order_independent() -> None:
    assert content_id([b"a", b"b"]) == content_id([b"b", b"a"])
    assert content_id([b"a", b"b"]) != content_id([b"a", b"c"])
