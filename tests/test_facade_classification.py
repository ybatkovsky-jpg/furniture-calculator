"""P3/этап 8: конфликт door_count и kind не превращает ящики в двери."""

from __future__ import annotations

from app.services.facade_classification import correct_missing_doors
from app.services.scale_calc import ScaledFacade


def _facade(kind: str) -> ScaledFacade:
    return ScaledFacade(
        zone="lower",
        width_mm=915,
        height_mm=720,
        bbox_x_pct=0,
        bbox_w_pct=50,
        element_kind=kind,
    )


def test_drawers_are_not_reclassified_as_doors_by_door_count() -> None:
    facades = [_facade("drawer"), _facade("drawer")]
    assert correct_missing_doors(facades, 2) == 0
    assert all(item.element_kind == "drawer" for item in facades)


def test_existing_doors_are_not_changed() -> None:
    facades = [_facade("door"), _facade("drawer")]
    assert correct_missing_doors(facades, 2) == 0
    assert facades[1].element_kind == "drawer"


def test_zero_door_count_changes_nothing() -> None:
    facades = [_facade("drawer")]
    assert correct_missing_doors(facades, 0) == 0
