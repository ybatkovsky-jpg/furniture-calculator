"""P0-01/P0-02: сохранённые наблюдения и геометрическая группировка корпусов."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.observation_grouping import (
    group_observations,
    observations_from_raw,
)
from app.services.recognition_replay import reprocess_observation

FIXTURE = Path(__file__).parent / "fixtures" / "recognition" / "e2e03_observation.json"


def _raw_trace() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_trace_no_dimensions_detects_six_carcasses_and_keeps_every_observation():
    result = reprocess_observation(_raw_trace())
    assert result["status"] == "needs_dimensions"
    assert result["scale_ok"] is False
    assert result["can_issue_kp"] is False
    assert len(result["objects"]) == 6
    accounting = result["observation_accounting"]
    assert accounting["raw_facades"] == 8
    assert accounting["grouped_observations"] == 8
    assert accounting["unaccounted"] == 0
    assert accounting["lost_after_grouping"] == 0

    by_zone_width = [
        (obj["zone"], obj["bbox_pct"]["x"], obj["bbox_pct"]["w"])
        for obj in result["objects"]
    ]
    assert by_zone_width == [
        ("lower", 4.0, 13.0),
        ("lower", 19.0, 11.0),
        ("lower", 31.0, 18.0),
        ("lower", 51.0, 12.0),
        ("lower", 66.0, 16.0),
        ("penal", 83.0, 13.0),
    ]
    counts = [
        (obj["door_count"], obj["drawer_count"], obj["niche_count"])
        for obj in result["objects"]
    ]
    assert counts == [
        (2, 0, 0), (0, 3, 0), (2, 0, 0),
        (1, 0, 0), (1, 0, 0), (1, 0, 0),
    ]
    assert result["modules"] == []
    assert "total_width_mm" in result["unresolved"]


def test_trace_with_manual_dimensions_is_editable_and_geometric():
    result = reprocess_observation(
        _raw_trace(), width_mm=4600, height_mm=2470, depth_mm=600,
    )
    assert result["status"] == "ready"
    assert result["scale_ok"] is True
    assert result["results_are_editable"] is True
    assert len(result["modules"]) == 6
    widths = [module["width"] for module in result["modules"]]
    assert all(abs(value - expected) <= 60 for value, expected in zip(
        widths, [700, 600, 1000, 700, 900, 700], strict=True,
    ))
    assert [module["height"] for module in result["modules"]] == [850] * 5 + [2389]
    assert all(module["depth"] == 600 for module in result["modules"])
    # Ящичный корпус не исчез и не превращён в двери.
    drawer_module = result["modules"][1]
    assert drawer_module["facades"]["count"] == 0
    assert drawer_module["drawers"] == {"count": 3}
    # Стекло видно у обеих витрин без добавления несуществующих дверей.
    assert [m["has_glass"] for m in result["modules"]] == [
        False, False, False, True, True, False,
    ]
    # Все исходные наблюдения остаются дочерними элементами.
    children = [
        child["index"]
        for module in result["modules"]
        for child in module["children"]
    ]
    assert sorted(children) == list(range(1, 9))
    assert sum(len(module["children"]) for module in result["modules"]) == 8


def test_drawer_only_carcass_does_not_disappear():
    raw = {
        "zone_type": "Кухня",
        "facades": [{
            "zone": "lower", "kind": "drawer",
            "bbox_x_pct": 10, "bbox_w_pct": 20,
            "bbox_y_pct": 50, "bbox_h_pct": 20,
        }],
        "drawer_indices": [1],
        "drawer_counts": {"1": 3},
    }
    result = reprocess_observation(raw)
    assert len(result["objects"]) == 1
    assert result["objects"][0]["drawer_count"] == 3
    result = reprocess_observation(
        raw, width_mm=600, height_mm=850, depth_mm=560,
    )
    assert len(result["modules"]) == 1
    module = result["modules"][0]
    assert module["facades"]["count"] == 0
    assert module["drawers"] == {"count": 3}


def test_open_carcass_niche_is_kept_as_object():
    raw = {
        "zone_type": "Кухня",
        "facades": [{
            "zone": "lower", "kind": "niche",
            "bbox_x_pct": 5, "bbox_w_pct": 25,
            "bbox_y_pct": 60, "bbox_h_pct": 20,
        }],
    }
    result = reprocess_observation(raw, width_mm=700, height_mm=850, depth_mm=560)
    assert len(result["objects"]) == 1
    assert result["objects"][0]["niche_count"] == 1
    assert len(result["modules"]) == 1
    module = result["modules"][0]
    assert module["type"] == "open_unit"
    assert module["facades"]["count"] == 0
    assert module["niches"] == 1
    assert module["children"][0]["kind"] == "niche"


def test_builtin_appliance_and_door_are_children_of_one_carcass():
    raw = {
        "zone_type": "Кухня",
        "facades": [
            {
                "zone": "lower", "kind": "door",
                "bbox_x_pct": 10, "bbox_w_pct": 20,
                "bbox_y_pct": 30, "bbox_h_pct": 15,
            },
            {
                "zone": "lower", "kind": "appliance",
                "bbox_x_pct": 10, "bbox_w_pct": 20,
                "bbox_y_pct": 45, "bbox_h_pct": 30,
            },
        ],
    }
    result = reprocess_observation(raw)
    assert len(result["objects"]) == 1
    obj = result["objects"][0]
    assert obj["door_count"] == 1
    assert obj["appliance_count"] == 1
    assert len(obj["children"]) == 2


def test_adjacent_identical_doors_split_when_gap_is_carcass_boundary():
    def door(x: int):
        return {
            "zone": "lower", "kind": "door",
            "bbox_x_pct": x, "bbox_w_pct": 10,
            "bbox_y_pct": 50, "bbox_h_pct": 25,
        }
    separate = {
        "zone_type": "Кухня",
        "facades": [door(0), door(16)],
    }
    result = reprocess_observation(separate)
    assert len(result["objects"]) == 2
    assert [obj["door_count"] for obj in result["objects"]] == [1, 1]

    one = {"zone_type": "Кухня", "facades": [door(0), door(10)]}
    result = reprocess_observation(one)
    assert len(result["objects"]) == 1
    assert result["objects"][0]["door_count"] == 2


def test_confirmed_carcass_boundaries_override_automatic_merge():
    raw = {
        "zone_type": "Кухня",
        "facades": [
            {"zone": "lower", "kind": "door", "bbox_x_pct": 0, "bbox_w_pct": 10,
             "bbox_y_pct": 50, "bbox_h_pct": 25},
            {"zone": "lower", "kind": "door", "bbox_x_pct": 10, "bbox_w_pct": 10,
             "bbox_y_pct": 50, "bbox_h_pct": 25},
        ],
        "confirmed_carcasses": [
            {"type": "lower_base", "zone": "lower",
             "bbox": {"x": 0, "y": 50, "w": 10, "h": 25}},
            {"type": "lower_base", "zone": "lower",
             "bbox": {"x": 10, "y": 50, "w": 10, "h": 25}},
        ],
    }
    result = reprocess_observation(raw)
    assert len(result["objects"]) == 2
    assert all(obj["explicit"] for obj in result["objects"])


def test_unknown_kind_is_not_dropped():
    raw = {
        "zone_type": "Кухня",
        "facades": [{
            "zone": "lower", "kind": "mystery",
            "bbox_x_pct": 0, "bbox_w_pct": 20,
            "bbox_y_pct": 40, "bbox_h_pct": 20,
        }],
    }
    result = reprocess_observation(raw)
    assert len(result["objects"]) == 1
    assert result["observation_accounting"]["unaccounted"] == 0
    assert result["objects"][0]["panel_count"] == 1


def test_group_observations_works_without_metric_scale_directly():
    observations, meta = observations_from_raw(_raw_trace())
    groups = group_observations(observations)
    assert meta["accounting"]["parsed_observations"] == 8
    assert len(groups) == 6
    assert sum(len(group.children) for group in groups) == 8


@pytest.mark.parametrize(
    ("width", "height", "depth"),
    [(0, 1000, 500), (-1, 1000, 500), (3000, 0, 500), (3000, 1000, 0)],
)
def test_invalid_dimensions_do_not_become_metric_result(width, height, depth):
    result = reprocess_observation(
        _raw_trace(), width_mm=width, height_mm=height, depth_mm=depth,
    )
    assert result["status"] == "needs_dimensions"
    assert result["modules"] == []
    assert result["can_issue_kp"] is False
