"""Фурнитура кухни считается только по текущему дереву, без старых batch."""

from __future__ import annotations

import scripts.bazis_kitchen_demo as demo


def leaf(name, thickness=0, bounds=True):
    return {
        "name": name,
        "count": None,
        "thickness": thickness,
        "bounds_mm": {"min": [0, 0, 0], "max": [1, 1, 1]} if bounds else None,
    }


def test_hardware_counts_only_from_current_objects():
    objects = [
        leaf("Чашка петли"),
        leaf("Чашка петли"),
        leaf("Ручка-скоба 96мм"),
        leaf("Евровинт 7x50"),
        leaf("Панель", thickness=16),
        leaf("Ручка-скоба 96мм", bounds=False),
    ]
    counts, _ = demo.hardware_counts(objects)
    assert counts == {"hinges": 2, "handles": 1}


def test_stale_batch_reader_is_removed():
    assert not hasattr(demo, "hardware_from_modules")
    assert not hasattr(demo, "MODULE_BATCH")
