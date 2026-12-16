"""Недостающая исходная фурнитура добавляется без цены и без удаления B3D."""

from __future__ import annotations

from app.services.source_hardware_overlay import overlay_source_hardware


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
