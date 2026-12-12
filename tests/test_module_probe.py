"""P2: нарезка модулей по полному bbox."""

from __future__ import annotations

from PIL import Image

from scripts.module_probe import crop_boxes


def test_crop_uses_full_bbox(tmp_path) -> None:
    image = Image.new("RGB", (100, 100), "white")
    modules = [
        {
            "bbox": {
                "x": 10,
                "y": 20,
                "w": 30,
                "h": 40,
                "complete": True,
            }
        }
    ]
    result = crop_boxes(image, modules, tmp_path)
    assert result[0]["status"] == "cropped"
    crop = Image.open(result[0]["path"])
    assert crop.size == (30, 40)


def test_incomplete_bbox_is_not_guessed(tmp_path) -> None:
    image = Image.new("RGB", (100, 100), "white")
    result = crop_boxes(
        image, [{"bbox": {"x": 10, "w": 30, "complete": False}}], tmp_path
    )
    assert result[0]["status"] == "no_full_bbox"
