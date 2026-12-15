"""Набор аудита распознавания: 10 страниц, честный статус эталона."""

from __future__ import annotations

import json
from pathlib import Path


def test_recognition_audit_dataset_has_10_independent_pages():
    path = (
        Path("docs/bazis/recognition")
        / "RECOGNITION_AUDIT_10_2026-12-15.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data["items"]
    assert len(items) == 10
    assert len({item["id"] for item in items}) == 10
    assert sum(
        1 for item in items if item["label_status"] == "confirmed_owner"
    ) == 5
    assert sum(
        1 for item in items if item["label_status"] == "agent_reviewed"
    ) == 5
    for item in items:
        labels = item["labels"]
        assert labels["total_width_mm"] > 0
        assert labels["doors"] is not None
        assert item["source"]
    assert data["label_policy"]


def test_audit_reports_keep_baseline_and_fallback_separate():
    root = Path("docs/bazis/recognition")
    baseline = json.loads(
        (root / "RECOGNITION_AUDIT_10_RESULTS_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )
    fallback = json.loads(
        (
            root / "RECOGNITION_AUDIT_10_RESULTS_FALLBACK_2026-12-15.json"
        ).read_text(encoding="utf-8")
    )
    assert baseline["fallback_applied"] is False
    assert fallback["fallback_applied"] is True
    assert baseline["pages"] == fallback["pages"] == 10
    assert baseline["prompt_version_run"]
    assert baseline["prompt_version_current"]
