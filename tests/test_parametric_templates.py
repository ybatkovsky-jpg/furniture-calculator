"""15 шаблонов P1.5: состав, деталировка, кромка, фурнитура, допущения."""

from __future__ import annotations

import math

import pytest

from app.domain.parametric_templates import TEMPLATES, build_template, template_bom

REQUIRED = {
    "lower_door",
    "lower_double",
    "drawer_unit",
    "sink_base",
    "oven_base",
    "dishwasher_base",
    "upper_door",
    "upper_lift",
    "corner_lower",
    "corner_upper",
    "penal",
    "wardrobe_hinged",
    "open_shelf",
    "wall_cabinet",
    "chest_drawers",
}


def test_exactly_required_15_templates() -> None:
    assert set(TEMPLATES) == REQUIRED
    assert len(TEMPLATES) == 15


def test_every_template_has_positive_details() -> None:
    for key in TEMPLATES:
        result = template_bom(key)
        assert result["module"]["width"] > 0
        assert result["module"]["depth"] > 0
        assert result["module"]["height"] > 0
        assert result["parts"] > 0
        assert result["area_m2"] > 0
        assert result["edge_m"] > 0
        assert not math.isnan(result["area_m2"])
        assert result["assumptions"]


def test_every_detail_has_material_thickness_grain_and_edges() -> None:
    for key in TEMPLATES:
        result = template_bom(key)
        for detail in result["details"]:
            assert detail["material"]
            assert detail["thickness_mm"] > 0
            assert detail["width_mm"] > 0
            assert detail["height_mm"] > 0
            assert detail["quantity"] >= 1
            assert detail["grain_direction"] in {"vertical", "horizontal", None}
            if detail["name"] != "Задняя стенка":
                assert detail["edges"], detail["name"]


def test_lift_template_has_no_hinges_but_has_lift() -> None:
    result = template_bom("upper_lift")
    assert result["hardware"]["hinges"] == 0
    assert result["hardware"]["lift_mechanisms"] == 1


def test_drawer_templates_have_drawer_systems() -> None:
    assert template_bom("drawer_unit")["hardware"]["drawer_systems"] == 3
    assert template_bom("chest_drawers")["hardware"]["drawer_systems"] == 4


def test_appliance_templates_declare_unknown_cutout() -> None:
    for key in ("sink_base", "oven_base", "dishwasher_base"):
        result = template_bom(key)
        assert any("встроенная техника" in item for item in result["assumptions"])


def test_unknown_template_raises() -> None:
    with pytest.raises(KeyError):
        build_template("нет-такого")
