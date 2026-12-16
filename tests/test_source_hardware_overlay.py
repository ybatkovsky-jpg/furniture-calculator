"""Недостающая исходная фурнитура добавляется без цены и без удаления B3D."""

from __future__ import annotations

from app.services.source_hardware_overlay import (
    overlay_source_hardware,
    reconcile_source_hardware,
)


def test_overlay_adds_missing_source_hardware_once() -> None:
    source = [
        {"name": "Подъемный механизм AVENTOS", "quantity": 3},
        {"name": "петля накладная", "quantity": 4},
    ]
    products = [{
        "name": "M1",
        "extra_materials": [
            {"name": "Петля накладная", "quantity": 2, "unit": "шт"},
        ],
    }]
    result = overlay_source_hardware(source, products)
    added = result["added"]
    assert len(added) == 2
    by_category = {row["category"]: row["quantity"] for row in added}
    assert by_category["lift"] == 3
    assert by_category["hinge"] == 2
    lines = result["products"][0]["extra_materials"]
    assert len(lines) == 3
    assert all(
        line["price"] is None
        for line in lines
        if line.get("source") == "pro100_elements"
    )


def test_reconcile_trims_excess_and_adds_missing_source_hardware() -> None:
    source = [
        {"name": "петля накладная", "quantity": 4},
        {"name": "Подъемный механизм AVENTOS", "quantity": 1},
    ]
    products = [{
        "extra_materials": [
            {"name": "Петля накладная", "quantity": 6, "unit": "шт"},
            {"name": "Ручка-скоба", "quantity": 3, "unit": "шт"},
            {"name": "Профиль-ручка", "quantity": 2, "unit": "м"},
        ],
    }]
    result = reconcile_source_hardware(source, products)
    assert result["reduced"] == [{
        "category": "hinge",
        "name": "Петля накладная",
        "quantity": 2.0,
    }]
    assert result["removed"] == [{
        "category": "handle",
        "name": "Ручка-скоба",
        "quantity": 3.0,
    }]
    assert result["added"][0]["category"] == "lift"
    assert result["added"][0]["quantity"] == 1
    lines = result["products"][0]["extra_materials"]
    assert any(line.get("unit") == "м" for line in lines)


def test_overlay_adds_missing_profile_length_in_metres() -> None:
    products = [{
        "extra_materials": [
            {"name": "Профиль-ручка", "quantity": 1.0, "unit": "м"},
        ],
    }]
    result = overlay_source_hardware(
        [],
        products,
        source_profiles=[{
            "name": "Профиль GOLA",
            "length_mm": 682,
            "quantity": 2,
        }],
    )
    assert result["added"] == [{
        "category": "profile",
        "name": "Профиль GOLA",
        "quantity": 0.364,
    }]
    assert result["products"][0]["extra_materials"][-1]["unit"] == "м"
