"""Web-анализ выбранной проекции через view_bbox."""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from PIL import Image

from app.web import server


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (120, 80), (245, 245, 245)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_invalid_view_bbox_is_rejected() -> None:
    client = TestClient(server.app)
    response = client.post(
        "/api/analyze",
        files={"file": ("page.png", _png(), "image/png")},
        data={"mode": "structured", "view_bbox": "1,2,0,40"},
    )
    assert response.status_code == 400
    assert "view_bbox" in response.json()["detail"]


def test_structured_view_bbox_uses_cropped_view(monkeypatch) -> None:
    called = {}

    def fake_analyze_view(image_path, scope_bbox, *, crop_path, domain):
        called["scope"] = scope_bbox
        called["domain"] = domain
        return {
            "model": "test",
            "result": {
                "zone_type": "Кухня",
                "confidence": 0.8,
                "total_width_mm": 600,
                "modules": [{
                    "id": "M1",
                    "class": "base_cabinet",
                    "bbox_pct": [10, 10, 80, 80],
                    "width_mm": 600,
                    "height_mm": 820,
                    "depth_mm": 560,
                    "doors": [{"bbox_pct": [10, 10, 80, 80]}],
                    "drawers": [],
                    "shelves": [],
                    "niches": [],
                    "partitions": [],
                    "confidence": 0.8,
                    "unconfirmed": [],
                }],
            },
        }

    monkeypatch.setattr(server, "analyze_view", fake_analyze_view)
    monkeypatch.setattr(
        server, "refine_prediction", lambda prediction, path: prediction
    )
    client = TestClient(server.app)
    response = client.post(
        "/api/analyze",
        files={"file": ("page.png", _png(), "image/png")},
        data={
            "mode": "structured",
            "domain": "drawing",
            "view_bbox": "1, 2, 100, 60",
        },
    )
    assert response.status_code == 200, response.text
    assert called["scope"] == [1.0, 2.0, 100.0, 60.0]
    assert called["domain"] == "drawing"
    assert response.json()["mode"] == "structured"
