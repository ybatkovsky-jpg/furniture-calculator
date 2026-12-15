"""Три реальных E2E: артефакты, ограничения цены и исправления."""

from __future__ import annotations

import json
from pathlib import Path


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_real_e2e_report_keeps_diagnostic_prices_blocked():
    report = _load(
        Path(
            "docs/bazis/working_library/REAL_E2E_REPORT_2026-12-16.json"
        )
    )
    assert [p["project_id"] for p in report["projects"]] == [
        "REAL-01", "REAL-02", "REAL-03",
    ]
    for project in report["projects"]:
        assert project["status"] == "assembled"
        library = project["library"]
        assert library["client_price_allowed"] is False
        assert library["client_price_available"] is False
        assert library["diagnostic_cash"] > 0
        assert library["missing_purchase"] > 0
        assert project["manual_corrections"]["changed_fields"] > 0
        assert project["manual_corrections"]["changed_modules"] > 0
        assert project["independent"]["manager_cash"] > 0
        assert project["independent"]["panel_rows"] > 0


def test_real_e2e_b3d_artifacts_exist_and_match_panel_counts():
    report = _load(
        Path(
            "docs/bazis/working_library/REAL_E2E_REPORT_2026-12-16.json"
        )
    )
    for project in report["projects"]:
        project_id = project["project_id"]
        folder = (
            Path("docs/bazis/working_library/orders") / project_id
        )
        result = _load(folder / f"{project_id}_RESULT.json")
        e2e = _load(folder / f"{project_id}_E2E_RESULT.json")
        assert e2e["status"] == "ok"
        assert e2e["detailing_comparison"]["ok"] is True
        assert (
            result["geometry"]["total_panels"]
            == project["library"]["total_panels"]
        )
        assert result["detailing_source"] == "assembled_b3d_tree"
        assert (folder / f"{project_id}.b3d").is_file()
