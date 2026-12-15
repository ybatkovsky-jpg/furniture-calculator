"""Программа испытаний на 10 независимых исторических заказах."""

from __future__ import annotations

import json

from app.services.bazis_working_library import LIBRARY_DIR

REPORT = LIBRARY_DIR / "ORDER_ACCEPTANCE_10_2026-12-15.json"


def _report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def test_report_has_ten_independent_anonymized_orders():
    report = _report()
    assert report["orders"] == 10
    assert report["independent"] is True
    rows = report["rows"]
    assert len(rows) == 10
    assert [row["id"] for row in rows] == [
        f"ORDER_{index:02d}" for index in range(1, 11)
    ]
    for row in rows:
        assert set(row) == {
            "id", "confidence", "detailing", "pieces", "area_m2",
            "purchase_cost", "final_price", "calculation_seconds",
            "calculation_median_seconds", "ok",
        }
        assert "book" not in json.dumps(row, ensure_ascii=False).lower()
        assert "xlsx" not in json.dumps(row, ensure_ascii=False).lower()


def test_report_exposes_failures_without_hiding_them():
    report = _report()
    summary = report["summary"]
    rows = report["rows"]
    assert summary["ok_orders"] == sum(1 for row in rows if row["ok"])
    assert summary["ok_orders"] == 6
    assert summary["details_ok"] == 7
    assert summary["purchase_ok"] == 10
    assert summary["price_ok"] == 8
    for row in rows:
        details_ok = row["detailing"]["ok"]
        purchase_ok = row["purchase_cost"]["ok"]
        price_ok = row["final_price"]["ok"]
        assert row["ok"] == (
            details_ok and purchase_ok and price_ok
            and row["calculation_median_seconds"] <= 120.0
        )
        if not details_ok:
            assert row["detailing"]["fields_complete_share"] < 1.0
        if not price_ok:
            assert row["final_price"]["deviation"] > 0.05
    assert any(not row["ok"] for row in rows)
    assert summary["purchase_error_max"] <= 0.01
    assert summary["price_deviation_max"] > 0.05


def test_criteria_and_method_are_explicit():
    report = _report()
    criteria = report["criteria"]
    assert "1 %" in criteria["purchase_cost"]
    assert "5 %" in criteria["final_price"]
    assert "120" in criteria["calculation_time"]
    assert "1 %" in criteria["details"] or "размеры" in criteria["details"]
    assert "не включены" in report["note"]
