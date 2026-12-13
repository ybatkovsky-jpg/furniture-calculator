"""P2.1: количество ящичных систем из elements ПРО100."""

from __future__ import annotations

from scripts.pro100_dataset import count_drawer_systems


def element(name: str, quantity: float) -> dict:
    return {"name": name, "quantity": quantity}


def test_tandembox_components_count_as_one_system() -> None:
    elements = [
        element("TANDEMBOX Направляющая L-500", 2),
        element("TANDEMBOX Царга M-83", 2),
        element("TANDEMBOX Держатель задней стенки", 2),
        element("TANDEMBOX Передняя панель", 2),
        element("TANDEMBOX Ручка и поводок", 2),
    ]
    assert count_drawer_systems(elements) == 2


def test_no_rail_uses_tsarga_fallback() -> None:
    elements = [element("LEGRABOX Царга 177", 4)]
    assert count_drawer_systems(elements) == 4


def test_empty_items_is_zero() -> None:
    assert count_drawer_systems([]) == 0
