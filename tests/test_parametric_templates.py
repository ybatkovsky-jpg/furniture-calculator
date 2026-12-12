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


def test_hardware_uses_overridden_facades_and_drawers() -> None:
    result = template_bom(
        "lower_door",
        facades={"count": 2},
        drawers={"count": 1},
    )
    assert result["hardware"]["hinges"] == 4
    assert result["hardware"]["handles"] == 3
    assert result["hardware"]["drawer_systems"] == 1


def test_lift_override_removes_hinges() -> None:
    result = template_bom("upper_door", lift=True, handle_mode="lift")
    assert result["hardware"]["hinges"] == 0
    assert result["hardware"]["lift_mechanisms"] == 1
    assert result["hardware"]["handles"] == 0


def test_unknown_template_raises() -> None:
    with pytest.raises(KeyError):
        build_template("нет-такого")


# 45 контрольных конфигураций: 3 на каждый шаблон.
# Ожидаемые петли/опоры считаются независимой таблицей, а не кодом шаблонов.
_REF_HINGES = ((900, 2), (1600, 3), (2000, 4))


def _ref_hinges(height: int) -> int:
    for limit, count in _REF_HINGES:
        if height <= limit:
            return count
    return 5


def _configs():
    result = []
    for key, spec in TEMPLATES.items():
        typical = {}
        changed = {
            "width_mm": spec.width_mm + 200,
            "height_mm": spec.height_mm + 100,
            "depth_mm": spec.depth_mm + 50,
        }
        boundary = {
            "width_mm": 1800 if spec.width_mm <= 1200 else 300,
            "height_mm": 2400 if spec.height_mm < 2000 else 900,
        }
        result.extend(
            [
                (key, "typical", typical),
                (key, "changed", changed),
                (key, "boundary", boundary),
            ]
        )
    return result


def test_45_configurations_have_expected_hardware() -> None:
    configs = _configs()
    assert len(configs) == 45
    for key, label, overrides in configs:
        result = template_bom(key, **overrides)
        spec = TEMPLATES[key]
        module = result["module"]
        expected_hinges = 0 if spec.lift else _ref_hinges(module["height"] - 4) * spec.doors
        if not spec.lift:
            # Вес фасада может потребовать больше петель; проверяем нижнюю границу.
            assert result["hardware"]["hinges"] >= expected_hinges, (key, label)
        else:
            assert result["hardware"]["hinges"] == 0
        if not spec.floor_standing or spec.appliance == "dishwasher":
            expected_legs = 0
        elif module["width"] > 1200:
            expected_legs = 6
        else:
            expected_legs = 4
        assert result["hardware"]["legs"] == expected_legs, (key, label)
        assert result["total_pieces"] >= result["unique_parts"] > 0
