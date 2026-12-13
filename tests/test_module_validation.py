"""P1-08: проверка конструктивной реализуемости модуля."""

from __future__ import annotations

from app.services.image_analyzer import RecognizedModule
from app.services.module_validation import validate_module


def test_dimension_outside_range_is_reported() -> None:
    module = RecognizedModule(
        type="lower_base", width=6000, depth=560, height=716
    )
    entry = {
        "ranges": {
            "width_mm": [400, 1200],
            "depth_mm": [300, 700],
            "height_mm": [500, 900],
        }
    }
    issues = validate_module(module, entry)
    assert any("width_mm" in issue for issue in issues)


def test_too_narrow_door_is_reported() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=900,
        depth=560,
        height=716,
        facades={"count": 5},
    )
    issues = validate_module(module, {"ranges": {}})
    assert any("дверь" in issue for issue in issues)


def test_valid_module_has_no_issues() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        facades={"count": 1},
    )
    assert validate_module(module, {"ranges": {}}) == []
