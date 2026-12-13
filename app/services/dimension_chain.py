"""P0-07: проверка размерных цепочек."""

from __future__ import annotations


def chain_gap(total_mm: float, segments: list[float]) -> float | None:
    if total_mm <= 0 or not segments:
        return None
    return round(abs(sum(float(item) for item in segments) - float(total_mm)), 1)


def chain_ok(
    total_mm: float,
    segments: list[float],
    tolerance_mm: float | None = None,
) -> bool:
    gap = chain_gap(total_mm, segments)
    if gap is None:
        return False
    tolerance = tolerance_mm if tolerance_mm is not None else max(20.0, total_mm * 0.01)
    return gap <= tolerance
