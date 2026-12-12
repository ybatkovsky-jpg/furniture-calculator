"""Комплектность: обязательные элементы и предположения."""

from __future__ import annotations

from app.services.completeness import check_modules


def _module(**overrides):
    base = {
        "type": "lower_base",
        "width": 600,
        "height": 820,
        "depth": 560,
        "facades": {"count": 2},
        "drawers": {"count": 0},
    }
    base.update(overrides)
    return base


def _codes(report):
    return {issue["code"] for issue in report["issues"]}


def test_complete_module_with_hinges_and_handles_passes() -> None:
    report = check_modules(
        [_module()],
        {"hinges": {"id": 1}, "handles": {"id": 2}},
    )
    assert report["ok"] is True
    assert "back_wall_unconfirmed" in _codes(report)


def test_doors_without_hinges_are_blocked() -> None:
    report = check_modules([_module()], {"handles": {"id": 2}})
    assert report["ok"] is False
    assert "hinges_missing" in _codes(report)


def test_doors_without_handles_are_blocked() -> None:
    report = check_modules([_module()], {"hinges": {"id": 1}})
    assert report["ok"] is False
    assert "handles_missing" in _codes(report)


def test_gola_does_not_require_handles() -> None:
    report = check_modules(
        [_module(handle_mode="gola")], {"hinges": {"id": 1}}
    )
    assert "handles_missing" not in _codes(report)


def test_module_without_facades_is_assumption_not_blocker() -> None:
    report = check_modules(
        [_module(facades={"count": 0})],
        {"hinges": {"id": 1}, "handles": {"id": 2}},
    )
    assert "open_niche_assumed" in _codes(report)
    assert report["ok"] is True


def test_drawers_without_system_are_blocked() -> None:
    report = check_modules(
        [_module(drawers={"count": 2})],
        {"hinges": {"id": 1}, "handles": {"id": 2}},
    )
    assert report["ok"] is False
    assert "drawers_missing" in _codes(report)


def test_invalid_dimensions_and_unknown_type_block() -> None:
    report = check_modules(
        [_module(type="ufo", width=0)],
        {"hinges": {"id": 1}, "handles": {"id": 2}},
    )
    assert "unknown_type" in _codes(report)
    assert "invalid_dimensions" in _codes(report)


def test_led_voltage_mismatch_blocks() -> None:
    report = check_modules(
        [],
        led={
            "length_m": 3,
            "strip_voltage": 12,
            "psu_voltage": 24,
        },
    )
    assert report["ok"] is False
    assert "led_voltage_mismatch" in _codes(report)
