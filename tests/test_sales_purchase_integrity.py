"""Regression tests for diagnostic purchase overrides and drawer completeness."""
import pytest

from app.domain.cost_lines import build_cost_lines
from app.services.calc_engine import calculate_full_cost
from app.services.quantity_calc import MaterialQuantities
from app.services.sales_drawer_selection import select_drawer_systems


def test_partial_drawer_selection_cannot_release():
    quantities = MaterialQuantities(
        drawers_count=4,
        drawer_systems=[{"id": 1, "sku": "TEST", "name": "Test",
                         "quantity": 1, "price": 1000}],
    )
    result = build_cost_lines(quantities, {}, {})
    assert not result.can_issue_kp
    assert any("подобрано 1 из 4" in issue for issue in result.missing)


@pytest.mark.parametrize("width,depth", [(100, 560), (600, 200), (float("nan"), 560)])
def test_invalid_drawer_dimensions_remain_unresolved(width, depth):
    catalog = {"rows": [{
        "category": "Ящики", "is_complete_kit": True,
        "kit_scope": "drawer_system", "unit_price": 1000, "unit": "шт",
        "name": "BOYARD СТАРТ 116 мм с доводчиком", "article": "TEST",
    }]}
    result = select_drawer_systems([{
        "id": "M", "depth_mm": depth,
        "fronts": [{"id": "F", "kind": "drawer", "width_mm": width,
                    "height_mm": 176.2}],
    }], catalog=catalog)
    assert result["F"]["status"] == "unresolved"


def test_replaced_purchase_is_diagnostic_in_core():
    result = calculate_full_cost(
        [], {}, {}, [],
        options={"sales_purchase": {
            "replace_all": True,
            "extra_lines": [{"kind": "ldsp", "name": "Imported sheet",
                             "quantity": 2, "unit_price": 1000}],
        }},
    )
    assert result.can_issue_kp is False
    assert any("Ручная замена закупочных строк" in issue
               for issue in result.blocking_reasons)
