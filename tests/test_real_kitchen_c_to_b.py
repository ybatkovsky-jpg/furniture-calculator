"""Контур C → механизм выбора конструкций B."""

from __future__ import annotations

from pathlib import Path

from app.services.bazis_real_kitchen_c import (
    estimate_contour_c,
    load_recognition,
    normalize_modules,
)
from app.services.bazis_real_kitchen_library_review import candidates_for_module
from app.services.pricing_policy import coerce_policy
from tests.test_bazis_tier_estimate import catalog


def test_recognized_module_gets_library_candidates_from_b_selector():
    module = {
        "id": "rec-1", "type": "lower_base", "width": 600,
        "height": 820, "depth": 560, "facades": {"count": 2},
        "drawers": {"count": 4},
    }
    result = candidates_for_module(module, limit=3)
    assert result["recognized_type"] == "lower_base"
    assert result["library_type"] == "drawer_base"
    assert result["target_mm"] == {"width": 600.0, "height": 820.0, "depth": 560.0}
    assert result["candidates"]
    assert result["status"] == "needs_technologist_confirmation"
    assert result["reviewed_selection"] is None
    assert result["blocking_reasons"]


def test_contour_c_result_contains_b_library_selection():
    row = estimate_contour_c(
        catalog(), coerce_policy(None), recognition=load_recognition(),
    )
    selection = row["library_selection"]
    assert selection["all_selected_reviewed"] is False
    assert len(selection["modules"]) == len(row["modules"]) == 5
    assert all(
        item["status"] == "needs_technologist_confirmation"
        for item in selection["modules"]
    )
    assert all(
        item["candidates"] for item in selection["modules"]
    )
    # Контур C не подменяет неподтверждённые модули генератором.
    assert "build_real_kitchen_tree" not in Path(
        "app/services/bazis_real_kitchen_c.py"
    ).read_text(encoding="utf-8")


def test_c_norm_keeps_dimensions_for_b_selection():
    normalized = normalize_modules(load_recognition())
    module = normalized["modules"][0]
    assert module["width"] > 0
    assert module["height"] > 0
    assert module["depth"] > 0
    assert module["module_id"]
