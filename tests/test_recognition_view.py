"""Отдельная проекция: координаты возвращаются в систему листа."""

from __future__ import annotations

from PIL import Image

from app.services.recognition_view import (
    analyze_view,
    crop_view,
    map_prediction_to_page,
)


def test_crop_view_and_map_prediction_to_page(tmp_path) -> None:
    image = tmp_path / "page.png"
    Image.new("RGB", (1000, 800), "white").save(image)
    crop = crop_view(image, [100, 200, 400, 300], tmp_path / "crop.png")
    with Image.open(crop) as cropped:
        assert cropped.size == (400, 300)
    prediction = {
        "modules": [{
            "class": "wardrobe",
            "bbox_pct": [10, 20, 30, 40],
            "doors": [{"bbox_pct": [5, 5, 20, 20]}],
        }],
    }
    mapped = map_prediction_to_page(
        prediction, [100, 200, 400, 300], (1000, 800)
    )
    box = mapped["modules"][0]["bbox_pct"]
    assert box == [14.0, 32.5, 12.0, 15.0]
    door = mapped["modules"][0]["doors"][0]["bbox_pct"]
    assert door == [12.0, 26.875, 8.0, 7.5]


def test_view_uses_reserve_model_for_missing_bottom_drawer(
    tmp_path, monkeypatch
) -> None:
    image = tmp_path / "page.png"
    Image.new("RGB", (1000, 800), "white").save(image)
    calls = []

    def fake_analyzer(path, *, domain="drawing", model=None):
        calls.append(model)
        if len(calls) == 1:
            return {
                "result": {
                    "modules": [{
                        "class": "wardrobe",
                        "confidence": 0.6,
                        "bbox_pct": [0, 0, 100, 100],
                        "doors": [{"bbox_pct": [0, 0, 50, 70]}],
                        "drawers": [{"bbox_pct": [0, 98, 100, 2]}],
                    }],
                },
            }
        return {
            "result": {
                    "modules": [{
                        "class": "wardrobe",
                        "confidence": 0.9,
                    "bbox_pct": [0, 0, 100, 100],
                    "doors": [],
                    "drawers": [{"bbox_pct": [0, 70, 100, 30]}],
                }],
            },
        }

    monkeypatch.setattr(
        "app.services.recognition_view.analyze_structured",
        fake_analyzer,
    )
    result = analyze_view(
        image, [100, 200, 400, 300],
        crop_path=tmp_path / "crop.png",
        model="primary",
        reserve_model="reserve",
    )
    assert result["view_reserve_used"] is True
    assert calls == ["primary", "reserve"]
    assert len(result["result"]["modules"][0]["drawers"]) == 1
