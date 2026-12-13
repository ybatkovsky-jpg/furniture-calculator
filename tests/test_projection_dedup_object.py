"""P3-06: дедупликация по явному physical_object_id."""

from __future__ import annotations

from app.services.image_analyzer import RecognizedModule
from app.services.projection_dedup import deduplicate_modules


def _module(page: str, kind: str, object_id: str | None, x: float = 0) -> RecognizedModule:
    return RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=720,
        page_id=page,
        physical_object_id=object_id,
        bbox={"x": x, "y": 0, "w": 100, "h": 100, "complete": True},
    )


def test_same_explicit_object_is_merged_across_pages() -> None:
    modules = [_module("p1", "carcass", "obj-1"), _module("p2", "carcass", "obj-1", x=200)]
    result = deduplicate_modules(modules)
    assert len(result) == 1
    assert "дубль" in " ".join(result[0].assumptions)


def test_different_explicit_objects_are_not_merged() -> None:
    modules = [
        _module("p1", "carcass", "obj-1"),
        _module("p2", "carcass", "obj-2"),
    ]
    assert len(deduplicate_modules(modules)) == 2


def test_same_bbox_without_object_id_is_not_merged_across_pages() -> None:
    modules = [_module("p1", "carcass", None), _module("p2", "carcass", None)]
    assert len(deduplicate_modules(modules)) == 2
