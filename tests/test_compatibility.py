"""Совместимость комплектующих: LED/БП, петли, ящики."""

from __future__ import annotations

from app.services.compatibility import (
    LedSpec,
    check_drawers,
    check_hinges,
    check_led,
    check_project,
    required_hinges,
)


def _codes(issues) -> set[str]:
    return {issue.code for issue in issues}


def test_led_voltage_mismatch_blocks() -> None:
    issues = check_led(LedSpec(length_m=3, strip_voltage=12, psu_voltage=24))
    assert "led_voltage_mismatch" in _codes(issues)
    assert any(issue.severity == "blocking" for issue in issues)


def test_led_power_overload_blocks() -> None:
    # 12 м × 9.6 Вт/м × 1.2 = 138 Вт > 100 Вт.
    issues = check_led(
        LedSpec(length_m=12, strip_voltage=24, psu_voltage=24, psu_watt=100)
    )
    assert "led_power_overload" in _codes(issues)


def test_led_power_is_split_between_supplies() -> None:
    issues = check_led(
        LedSpec(
            length_m=12,
            strip_voltage=24,
            psu_voltage=24,
            psu_watt=100,
            psu_count=2,
        )
    )
    assert "led_power_overload" not in _codes(issues)


def test_led_unknown_voltage_requires_supplier_data() -> None:
    issues = check_led(LedSpec(length_m=2, strip_voltage=None, psu_voltage=None))
    assert "led_voltage_unknown" in _codes(issues)
    assert all(issue.severity != "blocking" for issue in issues)


def test_led_long_chain_warns() -> None:
    issues = check_led(
        LedSpec(
            length_m=8,
            strip_voltage=24,
            psu_voltage=24,
            psu_watt=300,
            chain_length_m=8,
        )
    )
    assert "led_chain_too_long" in _codes(issues)


def test_sensor_voltage_mismatch_blocks() -> None:
    issues = check_led(
        LedSpec(
            length_m=2,
            strip_voltage=24,
            psu_voltage=24,
            sensor_voltage=12,
        )
    )
    assert "led_sensor_voltage_mismatch" in _codes(issues)


def test_required_hinges_by_height() -> None:
    assert required_hinges(800) == 2
    assert required_hinges(1500) == 3
    assert required_hinges(1900) == 4
    assert required_hinges(2500) == 5


def test_insufficient_hinges_blocks() -> None:
    issues = check_hinges(
        doors=2,
        hinge_count=3,
        door_height_mm=1900,
        door_weight_kg=10,
    )
    assert "hinges_insufficient" in _codes(issues)


def test_hinge_overload_blocks() -> None:
    issues = check_hinges(
        doors=1,
        hinge_count=2,
        door_height_mm=800,
        door_weight_kg=12,
    )
    assert "hinge_overload" in _codes(issues)


def test_drawer_width_over_series_blocks() -> None:
    issues = check_drawers(
        drawers=1,
        drawer_width_mm=1200,
        load_kg=20,
        series_max_width_mm=900,
        series_max_load_kg=30,
    )
    assert "drawer_width_over_series" in _codes(issues)


def test_project_reports_blocking_led() -> None:
    report = check_project(
        {
            "led": {
                "length_m": 6,
                "strip_voltage": 12,
                "psu_voltage": 24,
                "psu_watt": 100,
            }
        }
    )
    assert report["ok"] is False
    assert report["blocking"] >= 1
