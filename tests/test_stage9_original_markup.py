"""Этап 9 / P0-03: подготовленная разметка оригинальных листов."""

from __future__ import annotations

import json
from pathlib import Path

MARKUP = (
    Path(__file__).parent
    / "fixtures"
    / "recognition"
    / "original_bbox_markup.json"
)


def _inside(child: dict, parent: dict, tolerance: float = 1.0) -> bool:
    return (
        child["x"] >= parent["x"] - tolerance
        and child["y"] >= parent["y"] - tolerance
        and child["x"] + child["w"] <= parent["x"] + parent["w"] + tolerance
        and child["y"] + child["h"] <= parent["y"] + parent["h"] + tolerance
    )


def test_five_original_sheets_markup_is_complete_and_consistent():
    payload = json.loads(MARKUP.read_text(encoding="utf-8"))
    samples = payload["samples"]
    assert len(samples) == 5
    assert payload["issues"] == []
    for sample in samples:
        assert sample["image"].startswith("input_images/")
        assert sample["evaluation_region"]
        modules = {
            item["id"]: item
            for item in sample["objects"]
            if item["class"] == "module"
        }
        assert modules
        for item in sample["objects"]:
            box = item["bbox_pct"]
            assert box["w"] > 0 and box["h"] > 0
            assert _inside(box, sample["evaluation_region"], tolerance=0.01)
            if item["class"] != "module":
                assert item["module_id"] in modules
                assert _inside(box, modules[item["module_id"]]["bbox_pct"])
        counts = sample["counts"]
        assert counts["modules"] == len(modules)
        assert counts["doors"] == sum(
            1 for item in sample["objects"] if item["class"] == "door"
        )
        assert counts["drawers"] == sum(
            1 for item in sample["objects"] if item["class"] == "drawer"
        )
