"""Стенд приёмки: честные агрегаты, воздержание и обезличивание."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.benchmark_readiness import (
    aggregate,
    ape,
    build_report,
    fixture_parse_cases,
    manager_cases,
    render_markdown,
    summarize_manager,
)


def _manager_payload() -> list[dict]:
    return [
        {
            "name": "клиент-1",
            "manager": {
                "ldsp_sheets": 10,
                "edge_m": 100,
                "hinges": 20,
                "drawers": 4,
                "cost": {"cost_price": 100000, "cash": 200000},
            },
            "system": {
                "ldsp_sheets": 12,
                "edge_perimeter_m": 120,
                "elements": {"hinges": 25, "drawers": 4},
            },
        },
        {
            "name": "клиент-2",
            "manager": {"ldsp_sheets": 5, "edge_m": 50, "hinges": 10, "drawers": 0},
            "system": {"ldsp_sheets": 5, "edge_perimeter_m": 50, "elements": {"hinges": 10}},
        },
    ]


def test_ape_and_zero_reference() -> None:
    assert ape(12, 10) == pytest.approx(0.2)
    with pytest.raises(ValueError):
        ape(1, 0)


def test_aggregate_reports_mean_median_max() -> None:
    stats = aggregate([0.1, 0.2, 0.3])
    assert stats["count"] == 3
    assert stats["mean"] == pytest.approx(0.2)
    assert stats["median"] == pytest.approx(0.2)
    assert stats["max"] == pytest.approx(0.3)


def test_manager_cases_drops_names_and_counts_abstentions(tmp_path) -> None:
    path = tmp_path / "bench.json"
    path.write_text(json.dumps(_manager_payload()), encoding="utf-8")

    cases = manager_cases(path)
    assert cases["cases"][0]["case"] == "ref_case_01"
    assert cases["cases"][0]["name_present"] is True
    assert "клиент-1" not in json.dumps(cases, ensure_ascii=False)
    assert "клиент-2" not in json.dumps(cases, ensure_ascii=False)
    assert cases["system_cost_present"] is False

    summary = summarize_manager(cases)
    assert summary["by_metric"]["ldsp_sheets"]["count"] == 2
    assert summary["by_metric"]["drawers"]["count"] == 1
    assert summary["by_metric"]["drawers"]["abstained"] == 1
    assert summary["price"]["count"] == 0


def test_manager_prices_are_measured_when_present(tmp_path) -> None:
    payload = _manager_payload()
    payload[0]["system"]["cost"] = {"cost_price": 110000, "cash": 180000}
    path = tmp_path / "bench.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    summary = summarize_manager(manager_cases(path))

    assert summary["price"]["count"] == 2
    assert summary["price"]["mean"] > 0


def test_fixture_parse_cases_pass_on_real_fixtures() -> None:
    report = fixture_parse_cases(
        Path("tests/fixtures/projects"),
        Path("tests/fixtures/expected"),
    )
    assert report["total"] >= 4
    assert report["passed"] == report["total"]


def test_report_marks_missing_manager_data_as_not_measured() -> None:
    fixtures = {"cases": [], "passed": 0, "total": 0}
    latency = {"median": 1, "p95": 1, "max": 1, "iterations": 1,
               "target_seconds": 120, "within_target": True}
    report = build_report(None, fixtures, latency)

    assert report["manager"]["status"] == "не измерено"
    assert report["acceptance"]["eligible_cases"] == 0
    assert "не измерено" in render_markdown(report)
