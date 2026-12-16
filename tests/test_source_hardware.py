"""Сверка исходной фурнитуры PRO100 с B3D-фурнитурой."""

from __future__ import annotations

from app.services.source_hardware import (
    compare_hardware,
    compare_profile_lengths,
)


def test_source_hardware_compare_finds_missing_and_shortfall() -> None:
    source = [
        {"name": "петля накладная", "quantity": 4},
        {"name": "ножка кухонная", "quantity": 8},
        {"name": "кран проходной", "quantity": 1},
    ]
    products = [{
        "extra_materials": [
            {"name": "Петля накладная\rPS0", "quantity": 2, "unit": "шт"},
            {"name": "Ножка пластик", "quantity": 8, "unit": "шт"},
            {
                "name": "Профиль-ручка\rKB93",
                "quantity": 2,
                "unit": "м",
            },
        ],
    }]
    result = compare_hardware(source, products)
    assert result["categories"]["hinge"] == {"source": 4.0, "b3d": 2.0}
    assert result["categories"]["leg"] == {"source": 8.0, "b3d": 8.0}
    assert result["shortfalls"] == [{"category": "hinge", "missing": 2.0}]
    assert result["unmapped_source"][0]["name"] == "кран проходной"


def test_profile_lengths_compare_source_pieces_with_b3d_metres() -> None:
    source = [{"name": "Профиль GOLA", "length_mm": 682, "quantity": 3}]
    products = [{
        "extra_materials": [
            {"name": "Профиль-ручка", "quantity": 1.5, "unit": "м"},
            {"name": "Петля", "quantity": 4, "unit": "шт"},
        ],
    }]
    result = compare_profile_lengths(source, products)
    assert result["source_m"] == 2.046
    assert result["b3d_m"] == 1.5
    assert result["delta_m"] == -0.546
