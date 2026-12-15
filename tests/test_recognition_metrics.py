"""Метрики распознавания: IoU, F1, форматы bbox и агрегация."""

from __future__ import annotations

from app.services.recognition_metrics import (
    aggregate_scores,
    bbox_pct_to_pixels,
    iou,
    match_boxes,
    score_page,
)


def test_bbox_formats_percent_per_mille_fraction_pixels():
    assert bbox_pct_to_pixels([10, 20, 30, 40], 1000, 500) == (
        100, 100, 300, 200
    )
    assert bbox_pct_to_pixels([100, 200, 300, 400], 2000, 1500) == (
        200, 300, 600, 600
    )
    assert bbox_pct_to_pixels([0.1, 0.2, 0.3, 0.4], 1000, 500) == (
        100, 100, 300, 200
    )
    assert bbox_pct_to_pixels([1600, 900, 100, 100], 2000, 1500) == (
        1600, 900, 100, 100
    )


def test_object_matching_precision_recall_f1_and_iou():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert iou((0, 0, 10, 10), (20, 20, 10, 10)) == 0.0
    predicted = [
        {"class": "door", "rect": (0, 0, 10, 10)},
        {"class": "door", "rect": (100, 100, 10, 10)},
        {"class": "drawer", "rect": (50, 50, 10, 10)},
    ]
    expected = [
        {"class": "door", "rect": (0, 0, 10, 10)},
        {"class": "door", "rect": (200, 200, 10, 10)},
        {"class": "drawer", "rect": (51, 51, 10, 10)},
    ]
    result = match_boxes(predicted, expected)
    assert result["classes"]["door"]["precision"] == 0.5
    assert result["classes"]["door"]["recall"] == 0.5
    assert result["classes"]["door"]["f1"] == 0.5
    assert result["classes"]["drawer"]["f1"] == 1.0
    assert result["false_objects"] == 1


def test_score_page_counts_width_and_materials():
    prediction = {
        "total_width_mm": 1100,
        "modules": [{
            "bbox_pct": [10, 10, 20, 30],
            "doors": [{"bbox_pct": [10, 10, 10, 30]}],
            "drawers": [{"bbox_pct": [20, 10, 10, 10]}],
            "shelves": [],
            "niches": [],
        }],
        "materials": ["ЛДСП белый", "ХДФ"],
    }
    labels = {
        "modules": 1, "doors": 1, "drawers": 1,
        "shelves": 1, "niches": 0,
        "width_mm": 1000,
        "materials": ["лдсп белый"],
        "objects": [{"class": "door", "bbox": [100, 100, 100, 300]}],
    }
    score = score_page(
        prediction, labels, image_width=1000, image_height=1000
    )
    assert score["count_errors"]["doors"] == 0
    assert score["count_errors"]["drawers"] == 0
    assert score["count_errors"]["shelves"] == 1
    assert score["count_errors"]["modules"] == 0
    assert score["width_relative_error"] == 0.1
    assert score["material_f1"] == round(2 * 1 * 0.5 / 1.5, 4)
    assert score["objects"]["classes"]["door"]["f1"] == 1.0


def test_aggregate_reports_unmeasured_fields_honestly():
    scores = [{
        "objects": None,
        "count_errors": {},
        "count_exact": {},
        "width_relative_error": None,
        "material_f1": None,
    }]
    report = aggregate_scores(scores)
    assert report["objects"]["pages"] == 0
    assert report["width"]["measured"] == 0
    assert report["width"]["mae_relative"] is None
    assert report["materials"]["measured"] == 0
