"""Переключаемый экспериментальный режим Web-распознавания."""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from PIL import Image

from app.web import server


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (80, 60), (240, 240, 240)).save(
        buffer, format="PNG"
    )
    return buffer.getvalue()


def test_structured_mode_creates_editable_web_quote(monkeypatch) -> None:
    def fake_structured(image_path, *, domain="drawing", **kwargs):
        return {
            "model": "openai/gpt-6-luna",
            "result": {
                "zone_type": "Кухня",
                "confidence": 0.8,
                "total_width_mm": 1100,
                "modules": [{
                    "id": "M1",
                    "class": "base_cabinet",
                    "bbox_pct": [10, 20, 30, 40],
                    "width_mm": 1100,
                    "height_mm": 820,
                    "depth_mm": 560,
                    "doors": [{"bbox_pct": [10, 20, 15, 40]}],
                    "drawers": [],
                    "shelves": [],
                    "niches": [],
                    "partitions": [],
                    "confidence": 0.8,
                    "unconfirmed": [],
                }],
            },
        }

    monkeypatch.setattr(server, "analyze_structured", fake_structured)
    client = TestClient(server.app)
    response = client.post(
        "/api/analyze",
        files={"file": ("test.png", _png(), "image/png")},
        data={"mode": "structured", "domain": "drawing"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ok"] is True
    assert data["mode"] == "structured"
    assert data["quote_id"]
    assert data["modules"][0]["type_key"] == "lower_base"
    assert data["modules"][0]["doors"] == 1
    assert data["can_issue_kp"] is False
    assert data["structured"]["modules"][0]["width_mm"] == 1100

    recalc = client.post(
        f"/api/recalc/{data['quote_id']}",
        json={"modules": [{
            "type": "lower_base", "width": 1100, "height": 820,
            "depth": 560, "quantity": 1,
            "facades": {"count": 1, "type": "doors"},
            "drawers": {"count": 0},
        }]},
    )
    assert recalc.status_code == 200, recalc.text


def test_default_mode_is_still_the_old_contour(monkeypatch) -> None:
    called = {"old": False}

    async def fake_old(image_path, *, owner=""):
        called["old"] = True
        return {"ok": True, "quote_id": "old-quote", "mode": "default"}

    monkeypatch.setattr(server, "_analyze_image_path", fake_old)
    client = TestClient(server.app)
    response = client.post(
        "/api/analyze",
        files={"file": ("test.png", _png(), "image/png")},
    )
    assert response.status_code == 200
    assert called["old"] is True
    assert response.json()["quote_id"] == "old-quote"
