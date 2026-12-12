"""Разбор книги менеджера: секции, количества, себестоимость."""

from __future__ import annotations

from openpyxl import Workbook

from scripts.manager_workbooks import (
    classify_line,
    extract_sheet,
    summarize_lines,
)


def _workbook_rows() -> list[tuple]:
    workbook = Workbook()
    sheet = workbook.active
    rows = [
        ("Наименование", "Цвет", "Поставщик", "С/С", "Количество", "Планируемая С/С"),
        ("ЛДСП",),
        ("EGGER ЛДСП", None, "Эксполайн", 6000, 3, 18000),
        ("LAMARTY текстуры", None, "ЛЕМАКОМ", 5600, 2, 11200),
        ("КРОМКА К ЛДСП",),
        ("EXTRAVERT 0,8*19", None, "МФ-ГРУПП", 32, 350, 11200),
        ("ХДФ",),
        ("ХДФ", None, None, 1380, 3, 4140),
        ("ПЕТЛИ BOYARD",),
        ("Петля Боярд EVO 90°", None, None, 165, 10, 1650),
        ("Петля мебельная без пружины", None, None, 145, 23, 3335),
        ("Blum холодильник ком. из 5ти петель", None, None, 500, 1, 500),
        ("РАСЧЁТ СТОИМОСТИ",),
        ("СЕБЕСТОИМОСТЬ", None, None, None, 40825),
        ("ИЗГОТОВЛЕНИЕ", None, None, None, 32660),
        ("ПРОЕКТИРОВКА", None, None, None, 3266),
        ("ПРОЧИЕ РАСХОДЫ", None, None, None, 2041),
        ("ИТОГО:", None, None, None, 81292),
        ("ПЛАНИРУЕМАЯ ПРИБЫЛЬ", None, None, None, 24388),
        ("ИТОГО:", None, None, None, 105680),
        ("ИТОГО за наличку:", None, None, None, 107327),
        ("безнал:", None, None, None, 121279.51),
    ]
    for index, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            sheet.cell(row=index, column=column, value=value)
    return [tuple(cell.value for cell in row) for row in sheet.iter_rows()]


def test_extract_sheet_reads_sections_and_totals() -> None:
    parsed = extract_sheet(_workbook_rows())
    assert parsed is not None
    summary = summarize_lines(parsed["lines"])
    assert summary["ldsp"] == 5
    assert summary["edge"] == 350
    assert summary["hdf"] == 3
    assert summary["hinges"] == 33
    assert summary["hinge_sets"] == 1
    assert summary["hinges_physical"] == 38
    assert parsed["totals"]["cost_price"] == 40825
    assert parsed["totals"]["cash"] == 107327
    assert parsed["totals"]["noncash"] == 121279.51


def test_extract_sheet_reports_quantity_without_amount() -> None:
    rows = [
        ("ЛДСП",),
        ("EGGER ЛДСП", None, None, 6000, 2, None),
        ("РАСЧЁТ СТОИМОСТИ",),
        ("СЕБЕСТОИМОСТЬ", None, None, None, 12000),
    ]
    parsed = extract_sheet(rows)
    line = parsed["lines"][0]
    assert line["quantity"] == 2
    assert line["amount_inferred"] is True


def test_extract_sheet_keeps_unnamed_rows_with_amount() -> None:
    """Строка без названия, но с суммой, — реальная позиция, а не мусор."""
    rows = [
        ("ЛДСП",),
        (None, None, None, 2000, 6, 12000),
        ("РАСЧЁТ СТОИМОСТИ",),
        ("СЕБЕСТОИМОСТЬ", None, None, None, 12000),
    ]
    parsed = extract_sheet(rows)
    line = parsed["lines"][0]
    assert line["metric"] == "ldsp"
    assert line["quantity"] == 6
    assert line["amount"] == 12000
    assert "без названия" in line["name"]


def test_classify_line_prefers_name_over_section() -> None:
    # «Алюминиевый фасад» внутри соседнего раздела — фасад, не кромка.
    assert classify_line("АЛЮМИНИЕВЫЙ ФАСАД", "edge", "КРОМКА К ЛДСП") == "facade"
    assert classify_line("EXTRAVERT 0,8*19", "edge", "КРОМКА К ЛДСП") == "edge"
    assert classify_line("Петля Боярд EVO", "hinges", "ПЕТЛИ BOYARD") == "hinges"
