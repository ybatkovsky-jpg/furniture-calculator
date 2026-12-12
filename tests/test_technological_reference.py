"""Пять технологических эталонов: состав, независимые значения, полнота."""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "technological_reference.json"


def _data():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_five_products_present() -> None:
    data = _data()
    assert len(data["products"]) == 5
    assert {item["id"] for item in data["products"]} == {
        "single_cabinet",
        "double_cabinet",
        "drawer_unit",
        "upper_cabinet",
        "wardrobe",
    }


def test_each_product_has_parts_and_cost() -> None:
    for product in _data()["products"]:
        assert product["parts"]
        assert product["cost_price"] > 0
        assert product["area_ldsp_m2"] > 0
        assert product["edge_m"] > 0
        assert product["hardware"]["confirmats"] > 0


def test_single_cabinet_reference_values() -> None:
    product = next(p for p in _data()["products"] if p["id"] == "single_cabinet")
    assert product["cost_price"] == 13049.11
    assert product["hardware"]["hinges"] == 2
    assert product["hardware"]["legs"] == 4


def test_wardrobe_has_rod_and_no_extra_hinges() -> None:
    product = next(p for p in _data()["products"] if p["id"] == "wardrobe")
    assert product["hardware"]["rod"] == 1
    assert product["hardware"]["hinges"] == 8


def test_five_additional_configurations_present() -> None:
    data = _data()
    assert len(data["additional_products"]) == 5
    for product in data["additional_products"]:
        assert product["parts"]
        assert product["cost_price"] > 0
        assert product["area_ldsp_m2"] > 0
        assert product["edge_m"] > 0
