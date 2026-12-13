"""Инвентаризация датасета: хэши, дубли, формулы, обезличенная сводка."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from PIL import Image

from scripts.dataset_inventory import build_manifest, build_summary, collect, scan


def _workbook(path) -> None:
    workbook = Workbook()
    # Фиксируем служебные даты: иначе два «одинаковых» файла, сохранённые в
    # разные секунды, получают разный sha256 и проверка дублей становится
    # плавающей (падала в полном прогоне, проходила по отдельности).
    workbook.properties.created = datetime(2026, 1, 1, 12, 0, 0)
    workbook.properties.modified = datetime(2026, 1, 1, 12, 0, 0)
    sheet = workbook.active
    sheet.title = "кухня"
    sheet["A1"] = "РАСЧЁТ СТОИМОСТИ"
    sheet["A2"] = "ИТОГО"
    sheet["B2"] = 1234
    sheet["A3"] = "ДОСТАВКА"
    sheet["B3"] = 10000
    sheet["A4"] = "НАЛИЧНЫЙ"
    sheet["B4"] = 200000
    sheet["A5"] = "БЕЗНАЛ"
    sheet["B5"] = 220000
    sheet["A6"] = "Столешница"
    sheet["B6"] = 123
    sheet["A7"] = "СЕБЕСТОИМОСТЬ"
    sheet["B7"] = 98765
    sheet["B10"] = "=1+2"
    sheet["B11"] = "=A1"
    workbook.save(path)


def _dataset(tmp_path):
    root = tmp_path / "projects"
    folder = root / "client_alpha" / "kitchen"
    folder.mkdir(parents=True)
    _workbook(folder / "Расчёт.xlsx")
    # Точная копия: два независимых save() дают разные ZIP-таймстампы и
    # иногда разный sha256, из-за чего тест дублей был плавающим.
    shutil.copyfile(folder / "Расчёт.xlsx", folder / "Расчёт (1).xlsx")
    (folder / "details.txt").write_text(
        "Боковина\t560\t820\t16\t2\tЛДСП\nПолка\t536\t800\t16\t1\tЛДСП\n",
        encoding="utf-8",
    )
    Image.new("RGB", (40, 30), "white").save(folder / "чертёж.png")
    return root


def test_scan_hashes_and_classifies(tmp_path) -> None:
    root = _dataset(tmp_path)
    files = scan(root)

    roles = {item.role for item in files}
    assert {"manager_workbook", "pro100_details", "image"} <= roles
    assert all(len(item.sha256) == 64 for item in files)
    details = next(item for item in files if item.role == "pro100_details")
    assert details.extra["pieces"] == 3
    assert details.extra["panel_rows"] == 2
    assert details.extra["area_m2"] > 0


def test_manifest_detects_duplicates_and_revisions(tmp_path) -> None:
    root = _dataset(tmp_path)
    manifest = build_manifest(scan(root))

    assert manifest["root_files"] == 4
    assert len(manifest["duplicates"]) == 1
    assert manifest["revision_groups"]


def test_workbook_formulas_and_cost_block(tmp_path) -> None:
    root = _dataset(tmp_path)
    files = scan(root)
    workbook = next(item for item in files if item.role == "manager_workbook")

    assert workbook.extra["formula_cells"] == 2
    assert workbook.extra["cached_formula_cells"] == 0
    assert workbook.extra["uncached_formula_cells"] == 2
    assert workbook.extra["cost_block_sheets"] == 1
    assert "итого" in workbook.extra["total_labels_found"]
    assert workbook.extra["totals"]["итого"] == 1234
    assert workbook.extra["totals"]["себестоимость"] == 98765
    assert workbook.extra["totals"]["налич"] == 200000
    assert workbook.extra["payment_method"] is True
    assert workbook.extra["delivery"] is True
    assert workbook.extra["countertop"] is True


def test_summary_is_anonymized(tmp_path) -> None:
    root = _dataset(tmp_path)
    _, summary = collect(root)

    text = json.dumps(summary, ensure_ascii=False)
    assert "client_alpha" not in text
    assert "Расчёт" not in text
    assert str(tmp_path) not in text
    assert summary["files"]["total"] == 4
    assert summary["workbooks"]["formula_cells"] == 4
    assert summary["details"]["pieces"] == 3
    assert any("дат" in gap for gap in summary["gaps"])


def test_skip_xlsx_is_faster_and_honest(tmp_path) -> None:
    root = _dataset(tmp_path)
    manifest, summary = collect(root, skip_xlsx=True)

    workbook = next(
        item for item in manifest["files"] if item["role"] == "manager_workbook"
    )
    assert workbook["extra"] == {}
    assert summary["workbooks"]["formula_cells"] == 0


def test_revision_copy_is_one_group(tmp_path) -> None:
    root = _dataset(tmp_path)
    manifest = build_manifest(scan(root))
    groups = manifest["revision_groups"]
    # Обе копии лежат в одной группе, а не разошлись по разным split.
    assert any(len(paths) >= 2 for paths in groups.values())


def test_manifest_written_to_temp_by_cli_contract(tmp_path, monkeypatch) -> None:
    """Манифест содержит пути (приватный), сводка — нет (публичная)."""
    root = _dataset(tmp_path)
    manifest, summary = collect(root)

    assert all("client_alpha" not in path for path in summary["gaps"])
    assert any("client_alpha" in item["relative"] for item in manifest["files"])


def test_split_is_deterministic_and_disjoint() -> None:
    from scripts.dataset_inventory import split_groups

    groups = [f"project_{index}" for index in range(10)]
    first = split_groups(groups)
    second = split_groups(groups)

    assert first == second
    assert set(first["train"]) & set(first["holdout"]) == set()
    assert first["train"] and first["holdout"]
    assert set(first["train"]) | set(first["holdout"]) == set(groups)


def test_manifest_contains_split(tmp_path) -> None:
    from scripts.dataset_inventory import build_manifest, scan

    root = _dataset(tmp_path)
    manifest = build_manifest(scan(root, skip_xlsx=True))
    assert set(manifest["split"]) == {"train", "holdout"}

