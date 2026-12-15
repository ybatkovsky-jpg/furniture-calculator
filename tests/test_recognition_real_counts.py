"""Реальные счётные метрики: фиксируем разрыв, а не подменяем bbox-F1."""

from __future__ import annotations

import json
from pathlib import Path


def test_real_page_count_f1_reports_available_classes_honestly():
    report = json.loads(
        Path(
            "docs/bazis/recognition/model_benchmark"
            "/REAL_COUNT_F1_2026-12-16.json"
        ).read_text(encoding="utf-8")
    )
    classes = report["classes"]
    assert classes["doors"]["pages"] == 9
    assert classes["doors"]["f1"] == 0.76
    assert classes["modules"]["f1"] == 1.0
    assert classes["drawers"]["f1"] == 1.0
    assert report["defined_classes"] == ["doors", "modules", "drawers"]
    assert report["macro_f1_defined"] == 0.92
    assert classes["shelves"]["f1"] is None
    assert classes["niches"]["f1"] is None
    assert "не bbox-F1" in report["note"]
