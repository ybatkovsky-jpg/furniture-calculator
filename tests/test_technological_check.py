"""Пять технологических эталонов должны проходить в CI, а не только в отчёте."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from app.domain.parts import EdgeOperation
from scripts.technological_check import _compare_parts, check

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "technological_reference.json"


def test_missing_edge_side_is_detected() -> None:
    line = SimpleNamespace(
        part="Боковина",
        quantity=1,
        width_mm=560,
        height_mm=720,
        thickness_mm=16,
        material="ЛДСП",
    )
    part = SimpleNamespace(
        name="Боковина",
        width_mm=560,
        height_mm=720,
        edge_operations=[
            EdgeOperation(
                side="front", edge_type="ПВХ", thickness_mm=0.8, length_mm=560
            )
        ],
    )
    module = SimpleNamespace(lines=[line], parts=[part])
    product = {
        "id": "edge_test",
        "parts": [
            {
                "name": "Боковина",
                "width_mm": 560,
                "height_mm": 720,
                "quantity": 1,
                "thickness_mm": 16,
                "material": "ЛДСП",
                "edges": ["front", "back"],
            }
        ],
    }
    problems = _compare_parts(product, [module])
    assert any("back" in problem for problem in problems)


def test_wrong_edge_length_is_detected() -> None:
    line = SimpleNamespace(
        part="Полка",
        quantity=1,
        width_mm=560,
        height_mm=500,
        thickness_mm=16,
        material="ЛДСП",
    )
    part = SimpleNamespace(
        name="Полка",
        width_mm=560,
        height_mm=500,
        edge_operations=[
            EdgeOperation(
                side="front", edge_type="ПВХ", thickness_mm=0.8, length_mm=400
            )
        ],
    )
    module = SimpleNamespace(lines=[line], parts=[part])
    product = {
        "id": "edge_len",
        "parts": [
            {
                "name": "Полка",
                "width_mm": 560,
                "height_mm": 500,
                "quantity": 1,
                "thickness_mm": 16,
                "material": "ЛДСП",
                "edges": ["front"],
            }
        ],
    }
    problems = _compare_parts(product, [module])
    assert any("кромка front" in problem for problem in problems)


def test_five_references_within_five_percent() -> None:
    reference = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = check(reference)
    assert len(report["products"]) == 10
    assert report["problems"] == []
    errors = [row["error"] for row in report["products"]]
    assert max(errors) <= 0.10
    assert sum(errors) / len(errors) <= 0.05
    assert all(row["can_issue_kp"] for row in report["products"])
