"""Альтернативная закупка: 0 missing, но КП остаётся заблокированным."""

from __future__ import annotations

import json
from pathlib import Path


def test_alternative_purchase_completeness_does_not_unlock_client_price():
    report = json.loads(
        Path(
            "docs/bazis/working_library"
            "/REAL_ALTERNATIVE_ESTIMATE_2026-12-16.json"
        ).read_text(encoding="utf-8")
    )
    assert [row["project_id"] for row in report["rows"]] == [
        "REAL-01", "REAL-02", "REAL-03",
    ]
    for row in report["rows"]:
        assert row["missing"] == 0
        assert row["purchase_alternative"] > 0
        assert row["client_price_available"] is False
        assert row["blocking_reasons"]
        assert row["alternative_lines"]
        for line in row["alternative_lines"]:
            assert line["confirmation_status"] == "alternative"
            assert line["amount"] is not None
