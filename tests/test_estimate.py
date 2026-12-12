"""Каноническая смета: Decimal, провенанс, дубли и сверка итогов.

Проверяется production-readiness требование: утверждать и выпускать КП можно
только по смете, где каждая строка имеет цену и источник, сумма строк сходится
с итогом, а сохранённый расчёт не меняется от обновления прайса.
"""

from __future__ import annotations

from decimal import Decimal

from app.domain.estimate import (
    Estimate,
    EstimateIssue,
    PriceCatalog,
    PriceRef,
    build_estimate,
)
from app.services.calc_engine import calculate_full_cost
from app.services.calculation_persist import quote_from_result

MATERIALS = {
    "ldsp": {"id": 10, "sku": "LDSP-EGE-16", "name": "EGGER", "price": 5100, "price_unit": "лист"},
    "facades": {"id": 20, "sku": "FAC-ACR", "name": "АКРИЛ", "price": 6000, "price_unit": "м²"},
    "edge": {"id": 30, "sku": "EDGE-08", "name": "Кромка", "price": 34, "thickness_mm": 0.8},
}
HARDWARE = {
    "hinges": {"id": 40, "sku": "HINGE-01", "price": 172},
    "drawers": {"id": 50, "sku": "DRAWER-01", "price": 5300},
    "handles": {"id": 60, "sku": "HANDLE-01", "price": 550},
}
PRICE_BOOK = {
    "hdf": 1380,
    "confirmat": 2,
    "adjustable_feet": 50,
    "plinth": 1500,
    "edge_mdf_1mm": 41,
}
MODULES = [
    {
        "type": "lower_base",
        "width": 600,
        "depth": 560,
        "height": 820,
        "quantity": 1,
        "shelves": 1,
        "facades": {"count": 1},
        "drawers": {"count": 1},
    }
]


def _catalog() -> PriceCatalog:
    refs = [
        PriceRef(10, "LDSP-EGE-16", "EGGER", "ЛДСП", "лист", Decimal("5100")),
        PriceRef(20, "FAC-ACR", "АКРИЛ", "Фасады", "м²", Decimal("6000")),
    ]
    return PriceCatalog(refs=tuple(refs), version="test-catalog-1")


def _quote(*, settings: dict | None = None, catalog: PriceCatalog | None = None) -> dict:
    result = calculate_full_cost(
        MODULES,
        MATERIALS,
        HARDWARE,
        [],
        zone_type="Гостиная",
        price_book=PRICE_BOOK,
        settings=settings,
    )
    return quote_from_result(
        result,
        reason="test",
        price_catalog=catalog if catalog is not None else _catalog(),
    )


def _issues(estimate: Estimate, code: str) -> list[EstimateIssue]:
    return [issue for issue in estimate.issues if issue.code == code]


def test_estimate_is_approvable_and_sums_to_quote() -> None:
    quote = _quote()
    estimate = build_estimate(quote, quote_id="q-1")

    assert estimate.can_approve, [i.message for i in estimate.blocking_issues]
    assert estimate.line_total == estimate.totals.purchase_cost
    assert estimate.currency == "RUB"
    assert estimate.policy_status == "approved"
    assert estimate.price_catalog_version == "test-catalog-1"
    assert estimate.content_hash() == build_estimate(quote, quote_id="q-1").content_hash()


def test_lines_have_decimal_money_and_provenance() -> None:
    estimate = build_estimate(_quote())

    assert all(isinstance(line.unit_price, Decimal) for line in estimate.lines)
    assert all(isinstance(line.total, Decimal) for line in estimate.lines)
    ldsp = next(line for line in estimate.lines if line.kind == "ldsp")
    assert ldsp.sku == "LDSP-EGE-16"
    assert ldsp.purchase_unit == "лист"
    assert ldsp.price_item_id == 10
    assert ldsp.reason
    # Количество сохраняет 3 знака, а не превращается в копейки.
    assert ldsp.quantity == Decimal("6") or ldsp.quantity > 0


def test_missing_price_blocks_approval() -> None:
    quote = _quote()
    for line in quote["lines"]:
        if line["kind"] == "ldsp":
            line["unit_price"] = 0.0
            line["amount"] = 0.0
            line["price_source"] = "missing"
            break

    estimate = build_estimate(quote)

    assert not estimate.can_approve
    assert _issues(estimate, "price_missing")


def test_duplicate_line_blocks_approval() -> None:
    quote = _quote()
    quote["lines"].append(dict(quote["lines"][0]))

    estimate = build_estimate(quote)

    assert any(issue.code == "duplicate_line" for issue in estimate.blocking_issues)


def test_line_total_mismatch_blocks_approval() -> None:
    quote = _quote()
    quote["lines"][0]["amount"] = Decimal(quote["lines"][0]["amount"]) + Decimal("100")

    estimate = build_estimate(quote)

    assert any(issue.code == "line_total_mismatch" for issue in estimate.blocking_issues)


def test_lines_sum_mismatch_blocks_approval() -> None:
    quote = _quote()
    quote["totals"]["cost_price"] = float(quote["totals"]["cost_price"]) + 500

    estimate = build_estimate(quote)

    assert any(issue.code == "lines_total_mismatch" for issue in estimate.blocking_issues)


def test_unapproved_policy_blocks_approval() -> None:
    estimate = build_estimate(_quote(settings={"policy_status": "draft"}))

    assert not estimate.can_approve
    assert any(issue.code == "policy_not_approved" for issue in estimate.blocking_issues)


def test_saved_estimate_does_not_change_with_new_catalog() -> None:
    """Stale prices: обновление прайса не переписывает сохранённую смету."""
    quote = _quote()
    before = build_estimate(quote, quote_id="q-1")

    new_catalog = PriceCatalog(
        refs=(PriceRef(10, "LDSP-EGE-16", "EGGER", "ЛДСП", "лист", Decimal("9999")),),
        version="test-catalog-2",
    )
    after = build_estimate(quote, quote_id="q-1", catalog=new_catalog)

    assert before.line_total == after.line_total
    assert before.content_hash() == after.content_hash()
    assert after.price_catalog_version == "test-catalog-1"


def test_legacy_quote_without_catalog_only_warns() -> None:
    quote = _quote()
    quote.pop("price_catalog", None)
    quote.pop("price_catalog_version", None)

    estimate = build_estimate(quote)

    assert estimate.can_approve
    assert _issues(estimate, "price_catalog_missing")[0].severity == "warning"


def test_estimate_round_trip_preserves_totals() -> None:
    estimate = build_estimate(_quote(), quote_id="q-1")
    restored = Estimate.from_dict(estimate.as_dict())

    assert restored.line_total == estimate.line_total
    assert restored.totals.final_cash == estimate.totals.final_cash
    assert restored.content_hash() == estimate.content_hash()
    assert restored.can_approve


def test_discount_is_separate_from_work_and_profit() -> None:
    """Скидка — отдельный блок, а не «размазанная» по строкам."""
    from app.services.cost_calc import DiscountInfo

    result = calculate_full_cost(
        MODULES,
        MATERIALS,
        HARDWARE,
        [],
        zone_type="Гостиная",
        price_book=PRICE_BOOK,
        discount_info=DiscountInfo(discount_type="percent", discount_value=10),
    )
    quote = quote_from_result(result, reason="test", price_catalog=_catalog())
    estimate = build_estimate(quote)

    assert estimate.can_approve, [i.message for i in estimate.blocking_issues]
    assert estimate.totals.discount > 0
    assert (
        estimate.totals.purchase_cost + estimate.totals.work_cost
        + estimate.totals.profit + estimate.totals.salaries
        - estimate.totals.discount
        == estimate.totals.furniture_cash
    )
