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


def test_blocked_closed_carcass_has_explicit_reason():
    script = Path("scripts/adapt_simple_carcass.py").read_text(
        encoding="utf-8"
    )
    assert "Фасад|Двер|Ящик" in script
    assert "адаптация закрытого/ящичного корпуса не поддерживается" in script
    assert "badHoles" in script
    assert "Contour.Fit" in script
