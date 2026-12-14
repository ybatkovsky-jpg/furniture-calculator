"""Восстановление характеристик материалов на копии БД с провенансом."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from scripts.bazis_material_backfill import (
    apply_backfill,
    parse_format,
    parse_thickness,
)


def _make_db(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "create table price_items ("
        "id integer primary key, name text, category text, brand text, "
        "price_unit text, thickness_mm real, sheet_width_mm real, "
        "sheet_height_mm real, internal_id text, sku text, is_active int)"
    )
    rows = [
        (1, "EGGER ЛДСП", "ЛДСП", "EGGER", "лист", "CAT-1"),
        (2, "LAMARTY однотон", "ЛДСП", "LAMARTY", "лист", "CAT-2"),
        (3, "EVOGLOSS 16мм", "МДФ плиты", "EVOGLOSS", "лист", "CAT-3"),
        (4, "ТОМЛЕСДРЕВ белый", "ЛДСП", "ТОМЛЕСДРЕВ", "лист", "CAT-4"),
        (5, "Столешница ЛДСП", "Столешницы", None, "шт", "CAT-5"),
    ]
    for row in rows:
        connection.execute(
            "insert into price_items (id,name,category,brand,price_unit,"
            "internal_id,is_active) values (?,?,?,?,?,?,1)",
            row,
        )
    connection.commit()
    connection.close()


def _make_xlsx(path: Path, rows: list[list[object]]) -> None:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    workbook.close()


def test_parse_characteristics():
    assert parse_thickness("EVOGLOSS 18мм МАТ (2800*1220мм)") == (18.0,)
    assert parse_thickness("ФАСАДЫ ПВХ 10/16 мм") == (10.0, 16.0)
    assert parse_format("ЛДСП SLOTEX 3000*1200") == (3000, 1200, None)
    assert parse_format("СТЕНОВАЯ ПАНЕЛЬ 640*4100*8") == (4100, 640, 8.0)


def test_backfill_uses_sources_and_keeps_copy(tmp_path: Path):
    source = tmp_path / "source.db"
    _make_db(source)
    pro100 = tmp_path / "pro100"
    pro100.mkdir()
    (pro100 / "details.txt").write_text(
        "197\t755\t16\t1\tЛДСП\\Egger\\16 мм\\Однотонные декоры\\Белый W980\n",
        encoding="utf-8",
    )
    olga = tmp_path / "olga"
    (olga / "Olga_project" / "project").mkdir(parents=True)
    _make_xlsx(
        olga / "Olga_project" / "project" / "бланк заказа.xlsx",
        [["Материал корпуса 1", "ЛДСП 16 мм НЕБУЛА Ламарти"]],
    )
    template = tmp_path / "price.xlsx"
    _make_xlsx(template, [
        ["EVOGLOSS 16мм", "МФ-ГРУПП", 6200],
        ["EVOGLOSS 18мм МАТ и ГЛЯНЕЦ (2800*1220мм)", "МФ-ГРУПП", 6830],
        ["Столешница постформинг 38мм", None, 10000],
    ])
    target = tmp_path / "copy.db"
    result = apply_backfill(
        source, target, pro100_dir=pro100, olga_root=olga, template_xlsx=template,
    )

    connection = sqlite3.connect(target)
    connection.row_factory = sqlite3.Row
    items = {row["id"]: dict(row) for row in connection.execute("select * from price_items")}
    evidence = [dict(row) for row in connection.execute(
        "select * from price_characteristic_evidence"
    )]
    connection.close()

    assert items[1]["thickness_mm"] == 16
    assert (items[1]["sheet_width_mm"], items[1]["sheet_height_mm"]) == (2750, 1830)
    assert items[2]["thickness_mm"] == 16
    assert (items[2]["sheet_width_mm"], items[2]["sheet_height_mm"]) == (2800, 2070)
    assert items[3]["thickness_mm"] == 16
    assert items[5]["thickness_mm"] == 38
    # Формат ТОМЛЕСДРЕВ не подтверждён — поле остаётся пустым.
    assert items[4]["thickness_mm"] is None
    assert items[4]["sheet_width_mm"] is None

    assert evidence and all(row["source_type"] for row in evidence)
    assert any(row["source_type"] == "previous_project_pro100" for row in evidence)
    assert any(row["source_type"] == "previous_project_olga" for row in evidence)
    assert any(row["source_type"] == "price_item_name" for row in evidence)
    assert result["changed_items"] >= 4

    # Рабочая (исходная) БД не изменилась.
    connection = sqlite3.connect(source)
    original = connection.execute(
        "select thickness_mm, sheet_width_mm from price_items where id=1"
    ).fetchone()
    connection.close()
    assert original == (None, None)


def test_backfill_refuses_to_write_working_database(tmp_path: Path):
    source = tmp_path / "source.db"
    _make_db(source)
    try:
        apply_backfill(
            source, source, pro100_dir=tmp_path, olga_root=tmp_path,
            template_xlsx=tmp_path / "missing.xlsx",
        )
    except ValueError as exc:
        assert "рабочую БД" in str(exc)
    else:
        raise AssertionError("должен быть отказ от записи в рабочую БД")
