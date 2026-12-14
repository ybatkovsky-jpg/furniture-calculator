"""BAZ-06: готовый размер, заготовка, припуск и пропил разделены."""

from __future__ import annotations

from app.domain.bom import build_module_bom
from app.domain.parts import Part


def _part(**kwargs) -> Part:
    base = dict(
        id="p", module_id="m", name="Дно", material="ЛДСП",
        width_mm=600, height_mm=560, thickness_mm=16,
    )
    base.update(kwargs)
    return Part(**base)


def test_bom_uses_finished_size_without_unconfirmed_allowance() -> None:
    bom = build_module_bom(
        {"type": "lower_base", "width": 600, "depth": 560, "height": 820}
    )
    lines = {line.part: line for line in bom.lines}
    bottom = lines["Дно"]
    side = lines["Боковина"]
    assert (bottom.width_mm, bottom.height_mm) == (600, 560)
    assert (side.width_mm, side.height_mm) == (560, 820)
    assert bottom.finished_width_mm == 600
    assert bottom.cutting_width_mm == 600
    assert bottom.allowance_mm == 0.0
    assert bottom.kerf_mm == 4.0


def test_explicit_allowance_separates_finished_and_cutting() -> None:
    part = _part(finished_width_mm=600, finished_height_mm=560, allowance_mm=2)
    assert part.finished_width_mm == 600
    assert part.cutting_width_mm == 602
    assert part.width_mm == 602
    assert part.kerf_mm == 4.0


def test_no_part_exceeds_module_dimensions() -> None:
    bom = build_module_bom(
        {"type": "lower_base", "width": 600, "depth": 560, "height": 820}
    )
    for part in bom.parts:
        if part.name in {"Боковина", "Дно", "Крыша", "Полка"}:
            assert part.finished_width_mm <= 600
            assert part.finished_height_mm <= 820
