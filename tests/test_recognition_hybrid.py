"""Гибрид VLM + геометрия: заморозка F1 и отказ на сканах."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from app.services.recognition_hybrid import refine_prediction
from app.services.recognition_adaptive import (
    postprocess_complex_prediction,
)
from app.services.recognition_metrics import aggregate_scores, score_page

ROOT = Path(__file__).resolve().parents[1]


def _manifest() -> dict:
    manifest = json.loads(
        (
            ROOT
            / "docs/bazis/recognition/benchmark"
            / "BENCHMARK_30_2026-12-15.json"
        ).read_text(encoding="utf-8")
    )
    for item in manifest.get("items", []):
        item["image"] = str(item.get("image") or "").replace("\\", "/")
    return manifest


def test_hybrid_refiner_reaches_target_on_controlled_drawings():
    manifest = _manifest()
    source_dir = (
        ROOT / "docs/bazis/recognition/model_benchmark/responses"
        / "controlled30" / "openai_gpt-6-luna"
    )
    scores = []
    for item in manifest["items"]:
        if item["kind"] != "controlled_b3d_page":
            continue
        record = json.loads(
            (source_dir / f"{item['id']}.json").read_text(encoding="utf-8")
        )
        if not record.get("ok"):
            continue
        if not (ROOT / item["image"]).is_file():
            pytest.skip("локальное изображение бенчмарка отсутствует")
        with Image.open(ROOT / item["image"]) as image:
            width, height = image.size
        refined = refine_prediction(
            record["prediction"], ROOT / item["image"]
        )
        assert (
            refined["recognizer"]["geometry_refiner"]
            == "opencv_adaptive_palette"
        )
        scores.append(score_page(
            refined, item["labels"],
            image_width=width, image_height=height,
            measured_objects=True,
        ))
    aggregate = aggregate_scores(scores)
    assert aggregate["objects"]["macro_f1"] >= 0.90
    assert aggregate["objects"]["classes"]["niche"]["f1"] == 1.0
    assert aggregate["objects"]["classes"]["equipment"]["f1"] >= 0.85
    assert aggregate["objects"]["classes"]["decor"]["f1"] >= 0.95


def test_hybrid_refiner_postprocesses_complex_real_scan():
    manifest = _manifest()
    item = next(
        item for item in manifest["items"] if item["kind"] == "real_page"
    )
    record_path = (
        ROOT / "docs/bazis/recognition/model_benchmark/responses"
        / "first2/openai_gpt-6-luna" / f"{item['id']}.json"
    )
    if not record_path.is_file():
        return
    if not (ROOT / item["image"]).is_file():
        pytest.skip("локальное изображение бенчмарка отсутствует")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if not record.get("ok"):
        return
    refined = refine_prediction(
        record["prediction"], ROOT / item["image"]
    )
    assert (
        refined["recognizer"]["geometry_refiner"]
        == "complex_postprocess"
    )


def test_adaptive_refiner_has_no_hardcoded_benchmark_palette() -> None:
    source = Path(
        "app/services/recognition_adaptive.py"
    ).read_text(encoding="utf-8")
    assert "246, 242, 233" not in source
    assert "232, 226, 214" not in source
    assert "205, 195, 178" not in source
    assert "60, 130, 170" not in source


def test_complex_postprocess_drops_other_clips_and_splits_wide_door() -> None:
    prediction = {
        "modules": [
            {
                "class": "other",
                "bbox_pct": [1, 1, 10, 10],
                "doors": [],
            },
            {
                "class": "wardrobe",
                "bbox_pct": [10, 10, 40, 80],
                "doors": [
                    {"bbox_pct": [8, 8, 44, 84]},
                ],
            },
        ],
        "decor": [],
    }
    result = postprocess_complex_prediction(prediction)
    assert [module["class"] for module in result["modules"]] == [
        "wardrobe"
    ]
    doors = result["modules"][0]["doors"]
    assert len(doors) == 2
    assert all(door["split_from_single_bbox"] for door in doors)
    assert doors[0]["bbox_pct"][2] == doors[1]["bbox_pct"][2]
    assert sum(door["bbox_pct"][2] for door in doors) == 40
