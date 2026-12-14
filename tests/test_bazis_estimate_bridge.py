"""Мост БАЗИС → каноническая смета: перенос строк без нового расчёта цены.

Проверяется, что частичная закупочная оценка `build_procurement` попадает в
единое финансовое ядро (`Estimate`) один в один: те же строки, те же цены,
те же причины отсутствия цены. Клиентская цена, работы и прибыль не
появляются, а КП по такой смете запрещено.
"""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal

from app.domain.estimate import Estimate
from app.services.bazis_estimate_bridge import (
    PROCUREMENT_SOURCE,
    estimate_from_procurement,
)
from app.services.bazis_procurement import build_procurement
from app.services.bazis_spec import BazisSpec


def price(**changes):
    row = {"id": 1, "name": "Плита A", "sku": "A", "category": "ЛДСП",
           "unit_price": 1250.5, "price_unit": "м²", "thickness_mm": 16,
           "is_active": 1, "requires_manual_price": 0,
           "confirmation_status": "confirmed", "unit_conversion": 1,
           "price_source": "test price", "price_date": "2026-12-01"}
    return {**row, **changes}


def panel(**changes):
    row = {"source_path": "model.1", "material": "Плита A", "length_mm": 1000,
           "width_mm": 500, "thickness_mm": 16, "quantity": 1, "edges": []}
    return {**row, **changes}


def spec(panels=(), hardware=(), inventory=()):
    return BazisSpec({}, [{"panels": list(panels), "extra_materials": list(hardware),
                           "object_inventory": list(inventory)}])


def codes(estimate):
    return [issue.code for issue in estimate.issues]


def test_known_line_becomes_canonical_line_and_total():
    result = build_procurement(spec([panel()]), [price()], [])

    estimate = estimate_from_procurement(result, job_id="job-1")

    assert isinstance(estimate, Estimate)
    assert estimate.quote_id == "bazis:job-1"
    assert len(estimate.lines) == 1
    line = estimate.lines[0]
    assert line.quantity == Decimal("0.500")
    assert line.unit == "м²"
    assert line.unit_price == Decimal("1250.50")
    assert line.total == Decimal("625.25")
    assert line.purchase_quantity == line.quantity
    assert line.purchase_unit == "м²"
    assert line.source == PROCUREMENT_SOURCE
    assert estimate.line_total == Decimal("625.25")
    assert estimate.totals.purchase_cost == Decimal("625.25")
    assert estimate.price_catalog_version == result["price_version"]
    assert not estimate.can_approve


def test_lines_preserve_price_item_id_sku_and_kind():
    edge = {"name": "Кромка A", "length_mm": 704, "side": 1,
            "width_mm": 19, "thickness_mm": 0.4}
    edge_price = price(id=2, name="Кромка A", sku="E19", category="Кромка",
                       price_unit="м", thickness_mm=0.4, unit_price=34,
                       metadata_json={"width_mm": 19})
    result = build_procurement(spec([panel(edges=[edge])]), [price(), edge_price], [])

    estimate = estimate_from_procurement(result)

    assert [(line.price_item_id, line.sku) for line in estimate.lines] == [
        (1, "A"),
        (2, "E19"),
    ]
    panel_line, edge_line = estimate.lines
    assert (panel_line.kind, panel_line.category) == ("ldsp", "material")
    assert (edge_line.kind, edge_line.category) == ("edge", "material")
    assert panel_line.reason.startswith("закупка БАЗИС")
    assert edge_line.reason
    assert estimate.line_total == Decimal("649.19")
    assert estimate.totals.purchase_cost == Decimal("649.19")


def test_missing_rows_are_blocking_without_zero_price_lines():
    hardware = {"name": "Петля", "object_count": 20, "quantity": None,
                "purchase_verified": False}
    result = build_procurement(spec([panel()], hardware=[hardware]), [price()], [])

    estimate = estimate_from_procurement(result)

    assert [line.name for line in estimate.lines] == ["Плита A"]
    assert estimate.totals.purchase_cost == Decimal("625.25")
    issue = next(
        item for item in estimate.issues
        if item.code == "procurement_missing_hardware_purchase_quantity_unverified"
    )
    assert issue.severity == "blocking"
    assert issue.line_name == "Петля"
    assert "Петля" in issue.message
    assert not estimate.can_approve


def test_no_client_price_work_or_profit_is_visible():
    result = build_procurement(spec([panel()]), [price()], [])

    estimate = estimate_from_procurement(result)

    assert estimate.totals.purchase_cost == Decimal("625.25")
    for name in ("work_cost", "profit", "salaries", "tax", "discount",
                 "delivery_client", "furniture_cash", "final_cash", "final_noncash"):
        assert getattr(estimate.totals, name) == 0
    assert "procurement_incomplete" in codes(estimate)
    issue = next(item for item in estimate.issues
                 if item.code == "client_price_not_computed")
    assert issue.severity == "blocking"
    assert "работы" in issue.message and "прибыль" in issue.message
    assert not estimate.can_approve


def test_empty_procurement_gives_empty_estimate_and_issue():
    result = build_procurement(BazisSpec({}), [], [])

    estimate = estimate_from_procurement(result)

    assert estimate.lines == ()
    assert estimate.line_total == 0
    assert estimate.totals.purchase_cost == 0
    assert "empty_estimate" in codes(estimate)
    assert "procurement_incomplete" in codes(estimate)
    assert not estimate.can_approve
    assert estimate.as_dict()["can_approve"] is False


def test_policy_is_not_invented():
    result = build_procurement(spec([panel()]), [price()], [])

    draft = estimate_from_procurement(result)

    assert draft.policy_version == ""
    assert draft.policy_status == ""
    assert {"policy_version_missing", "policy_not_approved"} <= set(codes(draft))

    approved = estimate_from_procurement(
        result, policy_version="1.0", policy_status="approved"
    )
    assert approved.policy_version == "1.0"
    assert approved.policy_status == "approved"
    assert "policy_version_missing" not in codes(approved)
    assert "policy_not_approved" not in codes(approved)
    # Утверждённая политика не превращает частичную закупку в цену клиенту.
    assert not approved.can_approve


def test_procurement_input_is_not_mutated():
    result = build_procurement(spec([panel()]), [price()], [])
    before = deepcopy(result)

    estimate_from_procurement(
        result, job_id="job-2", policy_version="1.0", policy_status="approved"
    )

    assert result == before


def test_tampered_line_total_blocks_and_keeps_known_cost():
    result = build_procurement(spec([panel()]), [price()], [])
    result["lines"][0]["amount_rub"] = "999.99"

    estimate = estimate_from_procurement(result)

    assert estimate.lines[0].total == Decimal("999.99")
    assert estimate.totals.purchase_cost == Decimal("625.25")
    assert "procurement_lines_total_mismatch" in codes(estimate)
    assert not estimate.can_approve


def test_incomplete_line_is_not_zero_priced():
    result = build_procurement(spec([panel()]), [price()], [])
    result["lines"][0]["amount_rub"] = None

    estimate = estimate_from_procurement(result)

    assert estimate.lines == ()
    assert "procurement_line_invalid" in codes(estimate)
    assert "procurement_lines_total_mismatch" in codes(estimate)
    assert not estimate.can_approve


def test_quantity_rounding_is_explicit_not_silent():
    result = build_procurement(
        spec([panel(length_mm=1234, width_mm=567)]), [price()], []
    )

    estimate = estimate_from_procurement(result)

    assert estimate.lines[0].quantity == Decimal("0.700")
    assert estimate.totals.purchase_cost == Decimal(
        result["known_purchase_cost_rub"]
    )
    issue = next(item for item in estimate.issues
                 if item.code == "procurement_line_rounding")
    assert issue.severity == "warning"
    assert not estimate.can_approve


def test_spec_and_job_bind_estimate_and_expose_import_warnings():
    model = BazisSpec(
        {"name": "Кухня", "number": "42"},
        [{"panels": [panel()], "extra_materials": [], "object_inventory": []}],
        warnings=["Проект/Изделие[0]: неподдерживаемый элемент XML"],
    )
    result = build_procurement(model, [price()], [])

    estimate = estimate_from_procurement(result, spec=model)

    assert estimate.quote_id == "bazis:42"
    issue = next(item for item in estimate.issues if item.code == "spec_not_verified")
    assert issue.severity == "blocking"
    assert "1" in issue.message

    explicit = estimate_from_procurement(result, quote_id="q-1", job_id="job-1", spec=model)
    assert explicit.quote_id == "q-1"
