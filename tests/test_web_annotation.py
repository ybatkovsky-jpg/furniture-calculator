"""Web-разметка bbox реальных чертежей: сохранение и спорные элементы."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.services import recognition_annotation as annotation_service
from app.web import server


def _client() -> TestClient:
    return TestClient(server.app)


def test_annotation_page_and_tasks_are_available() -> None:
    client = _client()
    page = client.get("/annotation")
    assert page.status_code == 200
    assert "bbox-разметка реальных чертежей" in page.text
    assert "Выгрузить спорные" in page.text
    assert "Распознать выбранную проекцию" in page.text
    assert "form.append('view_bbox'" in page.text
    tasks = client.get("/api/annotation/tasks")
    assert tasks.status_code == 200
    rows = tasks.json()["tasks"]
    assert len(rows) == 12
    assert {row["split"] for row in rows} == {"train", "val", "test"}
    assert {
        row["id"] for row in rows if row["split"] == "test"
    } == {"album-page-0009", "album-page-0012"}
    assert client.get("/api/annotation/items/album-page-0001").status_code == 200


def test_annotation_save_only_exports_disputed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(annotation_service, "REAL_DIR", tmp_path / "real")
    monkeypatch.setattr(
        annotation_service, "EXPORT_PATH", tmp_path / "disputed.json"
    )
    client = _client()
    payload = {
        "image_size": [4961, 3508],
        "labels": [
            {
                "class": "module", "bbox": [100, 100, 500, 700],
                "disputed": False,
            },
            {
                "class": "door",
                "bbox": [120, 120, 200, 600],
                "disputed": True,
                "comment": "Проверить, дверь это или ящик",
            },
        ],
    }
    saved = client.post(
        "/api/annotation/items/album-page-0001", json=payload
    )
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["labels"]) == 2
    loaded = client.get("/api/annotation/items/album-page-0001")
    assert loaded.status_code == 200
    assert loaded.json()["labels"][1]["disputed"] is True
    export = client.post("/api/annotation/disputed/export")
    assert export.status_code == 200
    assert export.json()["items"] == 1
    disputed = json.loads(
        (tmp_path / "disputed.json").read_text(encoding="utf-8")
    )
    assert len(disputed["items"]) == 1
    assert disputed["items"][0]["task_id"] == "album-page-0001"
    assert disputed["items"][0]["class"] == "door"
    invalid = client.post(
        "/api/annotation/items/album-page-0001",
        json={"labels": [{"class": "unknown", "bbox": [1, 1, 2, 2]}]},
    )
    assert invalid.status_code == 400
