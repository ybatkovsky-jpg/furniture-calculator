"""Раскладка исходных панелей в банк B3D не меняет их размеры."""

from __future__ import annotations

from scripts.build_source_b3d import layout_panels


def test_layout_panels_keeps_dimensions_and_avoids_row_overlap() -> None:
    panels = [
        {"name": "A", "w": 2000, "h": 600, "t": 16},
        {"name": "B", "w": 2000, "h": 600, "t": 16},
        {"name": "C", "w": 2000, "h": 600, "t": 16},
        {"name": "D", "w": 300, "h": 400, "t": 10},
    ]
    placed = layout_panels(panels)
    assert [row["w"] for row in placed] == [2000, 2000, 2000, 300]
    assert len({(row["x"], row["y"]) for row in placed}) == 4
    for left, right in zip(placed, placed[1:]):
        if left["y"] == right["y"]:
            assert left["x"] + left["w"] <= right["x"]
