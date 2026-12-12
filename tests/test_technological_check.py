"""Пять технологических эталонов должны проходить в CI, а не только в отчёте."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.technological_check import check

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "technological_reference.json"


def test_five_references_within_five_percent() -> None:
    reference = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = check(reference)
    assert len(report["products"]) == 10
    assert report["problems"] == []
    errors = [row["error"] for row in report["products"]]
    assert max(errors) <= 0.10
    assert sum(errors) / len(errors) <= 0.05
    assert all(row["can_issue_kp"] for row in report["products"])
