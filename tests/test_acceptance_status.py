"""Сводный аудит не должен выдавать незавершённую приёмку за готовую."""

from __future__ import annotations

import json
from pathlib import Path


def test_acceptance_status_is_honest_about_remaining_gaps():
    status = json.loads(
        Path(
            "docs/bazis/ACCEPTANCE_STATUS_2026-12-16.json"
        ).read_text(encoding="utf-8")
    )
    assert status["overall_complete"] is False
    assert status["blocking"]
    assert status["recognition"]["controlled_target_0_90"] is True
    assert status["recognition"]["real_bbox_target_confirmed"] is False
    assert {
        row["project_id"] for row in status["purchase"]
    } == {"REAL-01", "REAL-02", "REAL-03"}
    for row in status["purchase"]:
        assert row["missing_alternative"] == 0
        assert row["client_price_available"] is False
    for row in status["cost"]:
        assert row["within_5_percent"] is False
