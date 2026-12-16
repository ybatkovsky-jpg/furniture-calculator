"""Отдельная проекция: координаты возвращаются в систему листа."""

from __future__ import annotations

from PIL import Image

from app.services.recognition_view import (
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
