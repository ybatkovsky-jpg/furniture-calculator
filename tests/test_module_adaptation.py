"""P1-06: параметрическая адаптация модуля."""

from __future__ import annotations

from app.services.image_analyzer import RecognizedModule
from app.services.module_adaptation import adapt_module


def test_wide_single_door_gets_second_door_and_partition() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=1800,
        depth=560,
        height=720,
        facades={"count": 1, "type": "doors"},
    )
    notes = adapt_module(module)
    assert module.facades["count"] == 2
    assert module.partitions >= 1
    assert notes


def test_narrow_module_is_unchanged() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=720,
        facades={"count": 1, "type": "doors"},
    )
    assert adapt_module(module) == []
    assert module.facades["count"] == 1
    assert module.partitions == 0


def test_open_unit_is_not_forced_to_doors() -> None:
    module = RecognizedModule(type="shelf_unit", width=1800, depth=400, height=1800)
    assert adapt_module(module) == []
