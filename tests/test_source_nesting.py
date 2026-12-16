"""Раскрой исходных панелей считается существующим nesting-ядром."""

from __future__ import annotations

from app.services.source_nesting import nest_source_panels


def test_source_panels_are_nested_and_skipped_material_is_reported() -> None:
    rows = [
        {
            "name": "Бок", "width_mm": 600, "height_mm": 800,
            "thickness_mm": 16, "quantity": 2, "family": "ldsp",
        },
        {
            "name": "Фасад", "width_mm": 600, "height_mm": 800,
            "thickness_mm": 18, "quantity": 1, "family": "facade",
        },
        {
            "name": "Камень", "width_mm": 1200, "height_mm": 600,
            "thickness_mm": 20, "quantity": 1, "family": "stone",
        },
    ]
    result = nest_source_panels(rows)
    assert result["panels_in"] == 3
    assert result["panels_used"] == 2
    assert result["panels_skipped_material"] == 1
    assert result["sheets"] >= 1
    assert result["used_area_m2"] >= 1.44
    assert result["sheet_area_m2"] >= result["used_area_m2"]
