"""P0-07: размерные цепочки."""

from __future__ import annotations

from app.services.dimension_chain import chain_gap, chain_ok


def test_chain_exact_and_tolerance() -> None:
    assert chain_gap(1800, [600, 600, 600]) == 0
    assert chain_ok(1800, [600, 600, 600])
    assert chain_ok(1800, [600, 600, 590], tolerance_mm=20)
    assert not chain_ok(1800, [600, 600, 500])


def test_chain_without_data() -> None:
    assert chain_gap(0, [600]) is None
    assert chain_gap(1800, []) is None
    assert not chain_ok(1800, [])
