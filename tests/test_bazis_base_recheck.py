"""Контроль повторного эксперимента базы: 700 мм = 650 + 50."""

from __future__ import annotations

import json
from pathlib import Path


def _evidence() -> dict:
    path = Path(__file__).resolve().parents[1] / "docs" / "bazis" / "base_700_recheck_2026-12-14.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_700_is_650_plus_50_not_600_plus_50():
    data = _evidence()
    source = data["source_of_recheck"]
    target = data["target"]
    result = data["reported_result"]
    assert source["width_mm"] == 650.0
    assert source["width_mm"] + result["delta_mm"] == result["after_reload_width_mm"]
    assert result["after_reload_width_mm"] == target["width_mm"] == 700.0
    assert result["after_reload_width_mm"] != 600.0 + result["delta_mm"]
    assert data["verdict"] == "correct"


def test_evidence_chain_keeps_job_ids_and_hashes():
    data = _evidence()
    assert data["reported_result"]["job_id"]
    assert data["source_of_recheck"]["evidence"]["job_id"]
    for key in ("sha256", "size_bytes"):
        assert data["source_of_recheck"][key]
    assert len(data["source_of_recheck"]["sha256"]) == 64
    assert data["source_of_recheck"]["evidence"]["after_reload_width_mm"] == 650.0
