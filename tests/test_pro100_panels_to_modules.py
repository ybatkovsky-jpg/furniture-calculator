"""P0: реконструкция корпусов из плоской деталировки ПРО100."""

from __future__ import annotations

from scripts.pro100_panels_to_modules import build_modules


def panel(width: int, height: int, thickness: float = 16.0, quantity: int = 1) -> dict:
    return {
        "width": width,
        "height": height,
        "thickness": thickness,
        "quantity": quantity,
        "material": "ЛДСП",
    }


def test_two_same_panels_without_top_are_not_a_carcass() -> None:
    panels = [panel(560, 720, quantity=2)]
    result = build_modules(panels)
    assert result["modules"] == 0


def test_two_sides_with_top_are_reconstructed_but_not_confirmed() -> None:
    panels = [panel(560, 720, quantity=2), panel(800, 560, quantity=2)]
    result = build_modules(panels)
    assert result["modules"] >= 1
    assert result["confirmed"] == 0
    assert result["details"][0]["confidence"] == "medium"


def test_deep_carcass_outside_old_narrow_range_is_allowed() -> None:
    panels = [panel(900, 720, quantity=2), panel(800, 900, quantity=1)]
    result = build_modules(panels)
    assert result["modules"] >= 1
