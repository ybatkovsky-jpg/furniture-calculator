"""Сравнение методов расхода: запас ≠ отход раскроя, методы не смешиваются."""

from __future__ import annotations

import pytest

from app.domain.material_methods import (
    METHOD_AREA_20,
    METHOD_AREA_30,
    METHOD_NESTING,
    METHOD_PARAMETRIC_10,
    compare_material_methods,
    compare_to_reference,
    nesting_method,
)
from app.domain.parts import Part


def _part(width: int, height: int, *, material: str = "ЛДСП", quantity: int = 1) -> Part:
    return Part(
        id=f"p-{width}-{height}-{quantity}",
        module_id="m1",
        name=f"Деталь {width}×{height}",
        material=material,
        width_mm=width,
        height_mm=height,
        thickness_mm=16,
        quantity=quantity,
    )


def _many(width: int = 700, height: int = 500, count: int = 40) -> list[Part]:
    return [_part(width, height, quantity=count)]


def test_methods_use_same_parts_area() -> None:
    results = compare_material_methods(_many())

    areas = {result.parts_area_m2 for result in results}
    assert len(areas) == 1
    assert areas.pop() == pytest.approx(14.0)


def test_reserve_methods_are_ordered() -> None:
    by_method = {result.method: result for result in compare_material_methods(_many())}

    assert by_method[METHOD_AREA_30].sheets >= by_method[METHOD_AREA_20].sheets
    assert by_method[METHOD_AREA_20].sheets >= by_method[METHOD_PARAMETRIC_10].sheets
    assert by_method[METHOD_AREA_30].reserve_m2 > by_method[METHOD_AREA_20].reserve_m2
    assert by_method[METHOD_AREA_20].reserve_m2 > by_method[METHOD_PARAMETRIC_10].reserve_m2


def test_nesting_has_no_estimate_reserve() -> None:
    results = {result.method: result for result in compare_material_methods(_many())}

    assert results[METHOD_NESTING].reserve_m2 == 0.0
    assert results[METHOD_NESTING].sheets > 0
    # Разница «площадь листов − площадь деталей» — физический отход.
    nesting = results[METHOD_NESTING]
    assert nesting.packing_waste_m2 == pytest.approx(
        nesting.sheet_area_m2 - nesting.parts_area_m2, abs=0.001
    )


def test_grain_blocks_rotation_and_can_leave_part_unplaced() -> None:
    parts = [_part(2000, 2500)]

    free = nesting_method(parts, sheet_width_mm=2800, sheet_height_mm=2070)
    locked = nesting_method(
        parts, sheet_width_mm=2800, sheet_height_mm=2070, grain_locked=True
    )

    assert free.sheets == 1
    assert free.unplaced_parts == 0
    assert locked.sheets == 0
    assert locked.unplaced_parts == 1
    assert any("поворот" in note for note in locked.notes)


def test_non_ldsp_parts_are_excluded() -> None:
    parts = [_part(700, 500, material="ХДФ", quantity=10)]
    results = compare_material_methods(parts)

    assert all(result.parts_area_m2 == 0 for result in results)
    assert all(result.sheets == 0 for result in results)


def test_compare_to_reference_reports_errors() -> None:
    results = compare_material_methods(_many())
    report = compare_to_reference(results, reference_sheets=4)

    assert report["reference_sheets"] == 4
    assert len(report["rows"]) == 4
    assert all("absolute_error" in row for row in report["rows"])
    assert 0 <= report["methods_within_10_percent"] <= 4


def test_compare_to_reference_rejects_zero() -> None:
    with pytest.raises(ValueError):
        compare_to_reference(compare_material_methods(_many()), reference_sheets=0)
