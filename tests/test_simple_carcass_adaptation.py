"""Проверка фактических отчётов адаптации открытого корпуса."""

from __future__ import annotations

import json
from pathlib import Path

BASE = Path("docs/bazis/working_library/b3d/adapted")


def _report(name: str) -> dict:
    return json.loads((BASE / name).read_text(encoding="utf-8"))


def test_width_depth_and_combined_adaptation_are_geometrically_valid():
    cases = [
        ("L2_w900.json", 900, 560),
        ("L2_d600.json", 800, 600),
        ("L2_w900_d600.json", 900, 600),
    ]
    for name, width, depth in cases:
        report = _report(name)
        result = report["result"]
        assert result["status"] == "success"
        assert result["after"]["width"] == width
        assert result["after"]["depth"] == depth
        assert result["after"]["height"] == 820
        assert result["after"]["panels"] == result["before"]["panels"] == 8
        assert result["after"]["badHoles"] == 0


def test_two_door_cabinet_width_depth_are_adapted():
    cases = [
        ("L1_w800.json", 800, None),
        ("L1_d600.json", 700, 600),
        ("L1_w800_d600.json", 800, 600),
    ]
    for name, width, depth in cases:
        report = _report(name)
        result = report["result"]
        assert result["status"] == "success"
        assert result["doorPanels"] == 2
        assert result["after"]["width"] == width
        if depth is not None:
            assert result["after"]["depth"] == depth
        assert result["after"]["panels"] == 10
        assert result["after"]["badHoles"] == 0


def test_two_drawer_unit_is_created_and_depth_adapted():
    conversion = _report("L3_2drawers.json")["result"]
    assert conversion["status"] == "success"
    assert conversion["frontsBefore"] == 4
    assert conversion["remainingFronts"] == 2
    assert conversion["remainingBoxes"] == 8
    assert conversion["remainingPanels"] == 17
    depth = _report("L3_2drawers_d600.json")["result"]
    assert depth["status"] == "success"
    assert depth["after"]["depth"] == 600
    assert depth["after"]["panels"] == 17
    assert depth["after"]["badHoles"] == 0
    # Ширина 700: два коннектора требуют проверки технолога.
    width = _report("L3_2drawers_w700.json")["result"]
    assert width["status"] == "success"
    assert width["after"]["width"] == 700
    assert width["after"]["badHoles"] == 2
    assert width["after"]["needs_tech_review"] is True
    assert width["after"]["production_ready"] is False


def test_blocked_closed_carcass_has_explicit_reason():
    script = Path("scripts/adapt_simple_carcass.py").read_text(
        encoding="utf-8"
    )
    assert "поддерживаются только двухъящичные корпуса" in script
    assert "смешанный корпус с дверями и ящиками" in script
    assert "поддерживаются только двухдверные корпуса" in script
    assert "badHoles" in script
    assert "Contour.Fit" in script
