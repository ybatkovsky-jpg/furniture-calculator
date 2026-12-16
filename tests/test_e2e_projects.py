"""Этап 4: три сквозных новых проекта, деталировка и стоимость сверены."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDERS = ROOT / "docs/bazis/working_library/orders"


def _path(value: str) -> Path:
    return Path(str(value).replace("\\", "/"))


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_three_e2e_projects_are_ok_and_measured():
    summary = _load(ORDERS / "E2E_3_RESULTS_2026-12-15.json")
    assert summary["summary"]["projects"] == [
        "E2E-01", "E2E-02", "E2E-03",
    ]
    assert set(summary["summary"]["statuses"].values()) == {"ok"}
    assert summary["summary"]["median_total_seconds"] > 0
    expected_panels = {"E2E-01": 43, "E2E-02": 64, "E2E-03": 89}
    for project_id in summary["summary"]["projects"]:
        folder = ORDERS / project_id
        result = _load(folder / f"{project_id}_E2E_RESULT.json")
        order_result = _load(folder / f"{project_id}_RESULT.json")
        assert result["status"] == "ok"
        assert result["confirmed"] is True
        assert result["detailing_source"] == "assembled_b3d_tree"
        assert result["geometry"]["total_panels"] == expected_panels[project_id]
        assert result["geometry"]["consistency"] is True
        assert result["detailing_comparison"]["ok"] is True
        assert all(
            module["panel_names_match"] and module["leaf_names_match"]
            for module in result["detailing_comparison"]["modules"]
        )
        assert result["cost_comparison"]["ok"] is True
        assert all(
            field["absolute_delta"] <= 0.01
            for field in result["cost_comparison"]["fields"]
        )
        for key in ("b3d_file", "tree_file", "visualization_file"):
            assert result[key]
            assert (
                ROOT / "docs/bazis/working_library" / _path(result[key])
            ).is_file()
        for key in ("library_records", "raw_b3d_trees"):
            assert (ROOT / _path(result["primary_documents"][key])).is_file()
        assert result["timings"]["total"] > 0
        assert result["timings"]["assembly"] > 0
        assert result["timings"]["tree_extraction"] > 0
        assert order_result["status"] == "assembled"


def test_three_projects_use_different_library_constructions():
    sets = []
    for project_id in ("E2E-01", "E2E-02", "E2E-03"):
        result = _load(ORDERS / project_id / f"{project_id}_RESULT.json")
        sets.append(tuple(
            row["selected_construction_id"]
            for row in result["plan"]["modules"]
        ))
    assert sets[0] == ("L1", "L2", "U1", "U3")
    assert sets[1] == ("L3", "L4", "U2", "T1")
    assert sets[2] == ("L1", "L3", "L4", "U1", "U2", "T1")
    assert len(set(sets)) == 3
