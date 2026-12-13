"""Этап A: паспорт и карантин проекта."""

from __future__ import annotations

from scripts.project_passports import build_passport


def _record(ldsp_manager: float = 12, ldsp_calc: float = 12) -> dict:
    return {
        "project": "Кухня",
        "sheet": "кухня",
        "book": "book.xlsx",
        "confidence": "high",
        "estimate": {
            "derived_cost": 100.0,
            "components": {"ldsp_sheets": ldsp_calc, "hdf_sheets": 3, "edge_m": 300},
        },
        "manager": {"cost": 110.0, "quantities": {"ldsp": ldsp_manager}},
        "error": 0.05,
    }


def test_consistent_project_is_calibration_not_quarantine() -> None:
    passport = build_passport(_record(), {"coverage": 0.9, "ldsp_ratio": 1.0})
    assert passport["quarantine"] == []
    assert passport["split"] == "calibration"
    assert passport["category"] == "кухня"


def test_impossible_ldsp_quantity_goes_to_quarantine() -> None:
    passport = build_passport(_record(ldsp_manager=2, ldsp_calc=8), {"ldsp_ratio": 0.25})
    assert passport["quarantine"]
    assert passport["split"] == "quarantine"


def test_low_coverage_is_review_not_quarantine() -> None:
    passport = build_passport(_record(), {"coverage": 0.2, "ldsp_ratio": 1.0})
    assert passport["quarantine"] == []
    assert passport["review_reasons"]
