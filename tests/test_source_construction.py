"""Источниковая конструкция из деталировки PRO100."""

from __future__ import annotations

from app.services.source_construction import (
    load_elements_report,
    load_materials_report,
    load_source_panels,
    load_source_profiles,
    source_panel_summary,
    source_panel_tree,
)


def test_source_details_preserve_panel_dimensions_and_quantity(tmp_path) -> None:
    details = tmp_path / "details.txt"
    details.write_text(
        "\n".join([
            "\t600\t400\t16\t2\tЦвета\\Белый",
            "\t800\t560\t18\t1\tЦвета\\Egger\\U763",
            "\t2000\t1800\t3\t1\tЦвета\\Белый",
        ]),
        encoding="utf-8",
    )
    rows = load_source_panels(details)
    assert len(rows) == 3
    assert rows[0]["width_mm"] == 600
    assert rows[0]["height_mm"] == 400
    assert rows[0]["quantity"] == 2
    assert rows[0]["family"] == "ldsp"  # «Цвета» при толщине 16
    assert rows[1]["family"] == "facade"
    assert rows[2]["family"] == "ldsp"
    summary = source_panel_summary(rows)
    assert summary["rows"] == 3
    assert summary["pieces"] == 4
    assert abs(summary["area_m2"] - (0.48 + 0.448 + 3.6)) < 1e-6
    tree = source_panel_tree(rows, project_name="TEST")
    assert len(tree["panels"]) == 4
    assert {
        (panel["w"], panel["h"]) for panel in tree["panels"]
    } == {(600, 400), (800, 560), (2000, 1800)}


def test_source_materials_and_elements_reports_are_parsed(tmp_path) -> None:
    materials = tmp_path / "materials.txt"
    materials.write_text(
        "ЛДСП\\Egger\\U763\t26,68\tм²\nЦвета\\Белый\t3\tшт\n",
        encoding="utf-8",
    )
    elements = tmp_path / "elements.txt"
    elements.write_text(
        "петля накладная\t16\nсаморез 4х16\t64\n",
        encoding="utf-8",
    )
    material_rows = load_materials_report(materials)
    assert material_rows[0]["name"] == "ЛДСП\\Egger\\U763"
    assert material_rows[0]["quantity"] == 26.68
    assert material_rows[0]["unit"] == "м²"
    element_rows = load_elements_report(elements)
    assert element_rows == [
        {"name": "петля накладная", "quantity": 16.0},
        {"name": "саморез 4х16", "quantity": 64.0},
    ]


def test_source_profile_rows_keep_length_and_section(tmp_path) -> None:
    details = tmp_path / "details.txt"
    details.write_text(
        "Профиль GOLA в модуль\t18\t20\t568\t3\tЦвета\\Белый\n",
        encoding="utf-8",
    )
    rows = load_source_profiles(details)
    assert len(rows) == 1
    assert rows[0]["length_mm"] == 568
    assert rows[0]["quantity"] == 3
    assert rows[0]["width_mm"] == 18
    assert rows[0]["height_mm"] == 20
