"""Исходная панельная деталировка считается тем же финансовым ядром."""

from __future__ import annotations

from app.services.source_estimate import source_panel_estimate


def test_source_panel_estimate_is_diagnostic_and_reports_missing() -> None:
    result = source_panel_estimate(
        "docs/pro100_reports/Санузел Полина/details.txt",
        "REAL-03",
    )
    assert result["panels"] == 161
    assert result["products"] == 1
    assert result["purchase_known"] == 39100
    assert result["complete"] is False
    assert result["missing"]
