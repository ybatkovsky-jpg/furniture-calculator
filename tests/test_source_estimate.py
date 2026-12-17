"""Исходная панельная деталировка считается тем же финансовым ядром."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.source_estimate import source_panel_estimate

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (ROOT / "data" / "furniture.db").is_file(),
    reason="рабочая БД не входит в CI",
)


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
    assert result["financial"]["final_cash"] > 0
    assert result["final_noncash_diagnostic"] > result["final_cash_diagnostic"]
    assert result["lines"]
    assert result["summary"]["rows"] > 0
    assert result["client_price"]["available"] is False
    assert "Предварительная" in result["source_note"]
