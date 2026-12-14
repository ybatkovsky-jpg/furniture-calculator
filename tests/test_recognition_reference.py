"""REC-02: независимый эталонный набор и метрики."""

from __future__ import annotations

from pathlib import Path

from scripts.eval_recognition_reference import (
    check_images,
    evaluate,
    iou,
    load_manifest,
    validate_manifest,
)

MANIFEST = Path("tests/fixtures/recognition_reference/manifest.json")


def test_manifest_is_valid_and_has_independent_sources() -> None:
    manifest = load_manifest(MANIFEST)
    assert validate_manifest(manifest) == []
    assert len(manifest["items"]) == 16
    confirmed = [
        item for item in manifest["items"] if item["label_status"] == "confirmed"
    ]
    assert len(confirmed) == 9
    assert {item["kind"] for item in confirmed} == {"album_page", "pro100_project"}
    assert all(
        "owner_brief" in item["source"] or "pro100" in item["source"]
        for item in confirmed
    )
    # Эталоны не должны содержать ответы модели/кэша.
    assert "recognition_cache" not in MANIFEST.read_text(encoding="utf-8")


def test_iou_basics() -> None:
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    assert iou([0, 0, 10, 10], [5, 0, 15, 10]) == 0.3333333333333333


def test_evaluate_exact_predictions() -> None:
    manifest = load_manifest(MANIFEST)
    predictions = {}
    for item in manifest["items"]:
        if item["label_status"] != "confirmed":
            continue
        if item["kind"] == "album_page":
            predictions[item["id"]] = {
                "total_width_mm": item["labels"]["total_width_mm"],
                "facades": item["labels"]["facades"],
            }
        else:
            predictions[item["id"]] = {
                "panels_count": item["labels"]["panels_count"],
            }
    report = evaluate(manifest, predictions)
    assert report["items_evaluated"] == 9
    assert report["width_mae"] == 0
    assert report["facade_exact_rate"] == 1
    assert report["panel_mae"] == 0


def test_metrics_are_not_hidden_by_missing_predictions() -> None:
    manifest = load_manifest(MANIFEST)
    predictions = {}
    for item in manifest["items"]:
        if item["label_status"] != "confirmed":
            continue
        if item["kind"] == "album_page":
            predictions[item["id"]] = {
                "total_width_mm": item["labels"]["total_width_mm"],
                "facades": item["labels"]["facades"] + 1,
            }
        else:
            predictions[item["id"]] = {"panels_count": item["labels"]["panels_count"]}
    predictions.pop("album-page-0001")
    report = evaluate(manifest, predictions)
    assert report["missing_predictions"] == ["album-page-0001"]
    assert report["facade_exact_rate"] == 0
    assert report["items_evaluated"] == 8


def test_local_images_match_hashes_when_present() -> None:
    manifest = load_manifest(MANIFEST)
    images = Path("data/recognition_reference/images")
    if not images.exists():
        return
    assert check_images(manifest, images) == []
