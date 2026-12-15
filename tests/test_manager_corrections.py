"""Журнал ручных правок менеджера в Web."""

from __future__ import annotations

from app.services.manager_corrections import (
    corrections_from_structured,
    diff_modules,
)


def _module(**overrides):
    data = {
        "type": "lower_base",
        "width": 600,
        "depth": 560,
        "height": 820,
        "quantity": 1,
        "facades": {"count": 2, "type": "doors"},
        "drawers": {"count": 0},
    }
    data.update(overrides)
    return data


def test_diff_modules_counts_fields_added_and_removed() -> None:
    before = [_module(), _module(width=800)]
    after = [_module(width=600), _module(width=900, drawers={"count": 2})]
    result = diff_modules(before, after)
    assert result["changed_modules"] == 1
    assert result["changed_fields"] == 2
    assert result["modules_before"] == 2
    assert result["modules_after"] == 2
    assert result["details"][0]["fields"] == ["width", "drawer_count"]

    added = diff_modules(before, after + [_module()])
    assert added["changed_modules"] == 2
    assert added["changed_fields"] == 2 + 8
    removed = diff_modules(before, [before[0]])
    assert removed["changed_modules"] == 1
    assert removed["changed_fields"] == 8


def test_diff_modules_does_not_count_identical_save() -> None:
    modules = [_module()]
    result = diff_modules(modules, modules)
    assert result["changed_modules"] == 0
    assert result["changed_fields"] == 0


def test_structured_corrections_reproduce_real_baseline_method() -> None:
    raw = [{
        "class": "base_cabinet",
        "width_mm": 600,
        "height_mm": 820,
        "depth_mm": 560,
        "doors": [{"bbox_pct": [1, 1, 2, 2]}],
        "drawers": [],
        "shelves": [{"bbox_pct": [1, 1, 2, 1]}],
        "partitions": [],
    }]
    confirmed = [{
        "type": "lower_base",
        "width": 600,
        "height": 820,
        "depth": 560,
        "facades": {"count": 1, "type": "doors"},
        "drawers": {"count": 0},
        "shelves": 1,
        "partitions": 0,
    }]
    result = corrections_from_structured(raw, confirmed)
    assert result["changed_fields"] == 1
    assert result["rows"][0]["changed_fields"] == ["type"]
