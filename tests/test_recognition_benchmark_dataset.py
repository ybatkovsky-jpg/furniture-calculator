"""Независимый набор 30 страниц и специализированные промпты."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_benchmark_manifest_has_30_items_and_existing_images():
    manifest = json.loads(
        Path(
            "docs/bazis/recognition/benchmark"
            "/BENCHMARK_30_2026-12-15.json"
        ).read_text(encoding="utf-8")
    )
    assert manifest["total"] == 30
    assert manifest["real_pages"] == 10
    assert manifest["controlled_pages"] == 20
    assert len(manifest["items"]) == 30
    assert len({item["id"] for item in manifest["items"]}) == 30
    missing = [
        item["image"] for item in manifest["items"]
        if not Path(item["image"]).is_file()
    ]
    if missing:
        pytest.skip(
            f"локальные изображения бенчмарка отсутствуют: {len(missing)}"
        )
    classes = set()
    for item in manifest["items"]:
        assert Path(item["image"]).is_file()
        assert item["label_status"]
        objects = item["labels"].get("objects") or []
        classes.update(obj["class"] for obj in objects)
        if item["kind"] == "controlled_b3d_page":
            assert objects
            assert item["labels"]["modules"] > 0
            for obj in objects:
                assert len(obj["bbox"]) == 4
                assert obj["bbox"][2] > 0 and obj["bbox"][3] > 0
    assert {"module", "door", "shelf", "niche", "equipment"} <= classes


def test_specialized_prompts_are_separate_and_remove_false_rules():
    paths = {
        domain: Path(f"prompts/recognition_{domain}.txt")
        for domain in ("photo", "render", "drawing", "album")
    }
    texts = {}
    for domain, path in paths.items():
        assert path.is_file()
        texts[domain] = path.read_text(encoding="utf-8")
        assert len(texts[domain]) > 100
        assert "ШН" not in texts[domain]
    assert len(set(texts.values())) == 4
    schema = Path("prompts/recognition_schema.txt").read_text(
        encoding="utf-8"
    )
    assert "Один физический корпус" in schema
    assert "невидим" in schema.lower()
    assert "null" in schema
    assert "bbox_pct" in schema


def test_structured_engine_converts_unconfirmed_modules_without_inventing():
    from app.services.recognition_engine import (
        build_prompt,
        needs_verification,
        to_legacy_modules,
    )

    assert "фотограф" in build_prompt("photo").lower()
    assert build_prompt("drawing") != build_prompt("render")
    result = {
        "modules": [{
            "id": "M1",
            "class": "wall_cabinet",
            "width_mm": None,
            "height_mm": None,
            "depth_mm": None,
            "doors": [{"glass": True}],
            "drawers": [],
            "shelves": [],
            "niches": [],
            "partitions": [],
            "confidence": 0.4,
            "unconfirmed": ["width", "depth"],
        }],
        "confidence": "low",
    }
    modules = to_legacy_modules(result)
    assert modules[0]["type"] == "upper_base"
    assert modules[0]["width"] == 0
    assert modules[0]["facades"] == {"count": 1, "type": "glass"}
    assert "width" in modules[0]["uncertain_fields"]
    check = needs_verification(result)
    assert check["needed"] is True
    assert any("width" in reason for reason in check["reasons"])
