"""Whole-sheet sales purchasing tests independent of the local price database."""
from app.domain.cost_lines import build_cost_lines
from app.services.quantity_calc import MaterialQuantities
from app.services.sales_facade_purchase import plan_sales_facade_sheets


def _selection(**overrides):
    return {
        "id": 10, "sku": "TEST-SHEET", "name": "Test sheet",
        "price": 3000, "price_unit": "лист",
        "sheet_width_mm": 1000, "sheet_height_mm": 1000,
        "grain_locked": False, **overrides,
    }


def _module():
    return {"id": "A", "sales_fronts": [
        {"kind": "hinged", "width_mm": 800, "height_mm": 600},
        {"kind": "drawer", "width_mm": 800, "height_mm": 600},
    ]}


def test_sheet_count_is_based_on_packing_not_area():
    selection = _selection()
    plan = plan_sales_facade_sheets([_module()], selection)
    assert plan is not None
    assert not plan.issues
    assert plan.nesting.sheets_count == 2  # 0.96 m² cannot fit onto one sheet
    result = build_cost_lines(
        MaterialQuantities(facades_area_m2=0.96), {"facades": selection}, {},
        facade_sheet_count=plan.nesting.sheets_count,
        facade_sheet_issues=plan.issues,
    )
    line = next(line for line in result.lines if line.kind == "facade")
    assert (line.quantity, line.unit, line.amount) == (2, "лист", 6000)
    assert line.sku == "TEST-SHEET"


def test_invalid_format_and_unplaced_block():
    bad = plan_sales_facade_sheets([_module()], _selection(sheet_width_mm=0))
    assert bad.issues
    small = plan_sales_facade_sheets(
        [_module()], _selection(sheet_width_mm=500, sheet_height_mm=500),
    )
    assert small.issues
    assert len(small.nesting.unplaced) == 2
    result = build_cost_lines(
        MaterialQuantities(facades_area_m2=0.96), {"facades": _selection()}, {},
        facade_sheet_count=small.nesting.sheets_count,
        facade_sheet_issues=small.issues,
    )
    assert not result.can_issue_kp


def test_separate_glass_and_multiple_decor_gate():
    glass = {"id": "G", "has_glass": True, "sales_fronts": [
        {"kind": "hinged", "width_mm": 500, "height_mm": 600, "material": "glass"},
    ]}
    plan = plan_sales_facade_sheets([glass], _selection())
    assert not plan.issues
    assert plan.nesting.sheets_count == 0
    mixed = plan_sales_facade_sheets(
        [_module()], [_selection(), _selection(id=11)],
    )
    assert mixed.issues


def test_non_sales_and_area_pricing_unchanged():
    assert plan_sales_facade_sheets([{"width": 800}], _selection()) is None
    assert plan_sales_facade_sheets(
        [_module()], _selection(price_unit="м²"),
    ) is None
    result = build_cost_lines(
        MaterialQuantities(facades_area_m2=0.96), {"facades": _selection()}, {},
    )
    assert next(line for line in result.lines if line.kind == "facade").unit == "м²"
