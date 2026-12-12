"""Сопоставление проектов ПРО100 и листов менеджера."""

from __future__ import annotations

from scripts.dataset_match import geometry_consistency, rooms_of, score_sheet


def test_kitchen_has_priority_over_wardrobe_word() -> None:
    assert rooms_of("Кухня без верхних шкафов") == {"kitchen"}


def test_different_rooms_do_not_match() -> None:
    assert score_sheet("Кухня Полина", "Санузел AGT", {"egger"}) == 0.0


def test_geometry_consistency_prefers_matching_sheet() -> None:
    project = {
        "by_thickness": {
            "16": {"area_m2": 49.95, "perimeter_m": 394.4, "pieces": 167}
        },
        "hinges_model": 29,
    }
    matching = {
        "summary": {"ldsp": 12, "edge": 350, "hinges": 40},
        "totals": {},
    }
    wrong = {
        "summary": {"ldsp": 3, "edge": 100, "hinges": 4},
        "totals": {},
    }
    good = geometry_consistency(project, matching)
    bad = geometry_consistency(project, wrong)
    assert good["expected_sheets"] == 12
    assert good["sheet_fit"] == 1.0
    assert bad["sheet_fit"] < 0.8
    assert good["edge_fit"] > bad["edge_fit"]
