"""Input geometry checks for the local sales form."""
import pytest

from app.services.sales_manual_order import build_modules


def _payload(**overrides):
    return {"modules": [{
        "type": "lower_base", "width": 800, "height": 720,
        "depth": 560, "doors": 2, "drawers": 1,
        "drawer_stack_height": 180, "shelves": 0, **overrides,
    }]}


def test_mixed_fronts_share_carcass_height():
    modules, _ = build_modules(_payload())
    module = modules[0]
    assert module["height_mm"] == 720
    assert module["shelves"] == 0
    assert [f["height_mm"] for f in module["fronts"]] == [174, 531, 531]
    area = sum(f["width_mm"] * f["height_mm"] for f in module["fronts"])
    assert area < 800 * 720


@pytest.mark.parametrize("changes", [
    {"drawer_stack_height": 0}, {"drawer_stack_height": 720},
    {"doors": 1.5}, {"doors": True}, {"width": float("nan")},
    {"drawers": 100000}, {"open_sections": 1},
    {"type": "open"},
])
def test_invalid_manual_input_is_rejected(changes):
    with pytest.raises(ValueError):
        build_modules(_payload(**changes))


def test_drawer_only_and_door_only_use_same_height_convention():
    drawer, _ = build_modules(_payload(type="drawer_base", doors=0))
    door, _ = build_modules(_payload(drawers=0, doors=1))
    assert drawer[0]["fronts"][0]["height_mm"] == 714
    assert door[0]["fronts"][0]["height_mm"] == 714
