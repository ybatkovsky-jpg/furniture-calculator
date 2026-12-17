"""Этап 8: Web-сценарий корпусов, выборочного уточнения и трёх вариантов."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.services import recognition_diagnostics as diagnostics
from app.services.recognition_diagnostics import RecognitionTrace
from app.services.recognition_workbench import (
    apply_edit,
    build_workbench_state,
    state_to_raw,
)
from app.services.recognition_replay import reprocess_observation
from app.web import workbench
from app.web.server import app

FIXTURE = (
    Path(__file__).parent / "fixtures" / "recognition" / "e2e03_observation.json"
)


def _raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_workbench_state_keeps_all_carcasses_and_children():
    state = build_workbench_state(_raw(), zone_type="Кухня")
    assert [item["id"] for item in state["carcasses"]] == [
        "C1", "C2", "C3", "C4", "C5", "C6",
    ]
    assert [len(item["children"]) for item in state["carcasses"]] == [
        2, 1, 2, 1, 1, 1,
    ]
    raw = state_to_raw(state)
    result = reprocess_observation(
        raw, width_mm=4600, height_mm=2470, depth_mm=600, zone_type="Кухня",
    )
    assert result["status"] == "ready"
    assert [module["width"] for module in result["modules"]] == [
        722, 610, 998, 665, 887, 720,
    ]


def test_merge_split_delete_add_carcasses():
    state = build_workbench_state(_raw(), zone_type="Кухня")
    merged = apply_edit(state, {"action": "merge", "ids": ["C1", "C2"]})
    assert len(merged["carcasses"]) == 5
    assert merged["carcasses"][0]["id"] == "C1"
    assert len(merged["carcasses"][0]["children"]) == 3
    assert merged["carcasses"][0]["origin"] == "confirmed"
    result = reprocess_observation(
        state_to_raw(merged), width_mm=4600, height_mm=2470, depth_mm=600,
    )
    assert result["status"] == "ready"
    assert len(result["modules"]) == 5

    split = apply_edit(state, {"action": "split", "id": "C1"})
    assert len(split["carcasses"]) == 7
    assert [item["id"] for item in split["carcasses"][:2]] == ["C1a", "C1b"]
    assert all(item["children"] for item in split["carcasses"][:2])

    deleted = apply_edit(state, {"action": "delete", "ids": ["C6"]})
    assert len(deleted["carcasses"]) == 5
    assert "C6" not in {item["id"] for item in deleted["carcasses"]}

    added = apply_edit(state, {
        "action": "add",
        "bbox_pct": {"x": 90, "y": 10, "w": 9, "h": 20},
        "zone": "upper",
        "children": [{
            "kind": "door",
            "bbox_pct": {"x": 90, "y": 10, "w": 4.5, "h": 20},
        }],
    })
    assert len(added["carcasses"]) == 7
    assert added["carcasses"][-1]["children"][0]["origin"] == "confirmed"
    assert added["carcasses"][-1]["children"][0]["source_index"] > 0


def _make_trace(tmp_path, monkeypatch) -> str:
    image = tmp_path / "drawing.png"
    Image.new("RGB", (400, 300), "white").save(image)
    monkeypatch.setattr(diagnostics, "TRACE_DIR", tmp_path / "traces")
    trace = RecognitionTrace(
        source_path=image,
        original_name=image.name,
        base_dir=tmp_path / "traces",
    )
    trace.save_json(_raw(), "parsed_response.json")
    trace.finalize(modules=[], meta={"total_width_mm": 0}, status="completed",
                   zone_type="Кухня")
    return trace.run_id


def test_web_workbench_refines_only_selected_carcasses(tmp_path, monkeypatch):
    run_id = _make_trace(tmp_path, monkeypatch)
    calls: list[str] = []

    async def fake_analyzer(crop_path, crop):
        calls.append(crop.id)
        return {
            "result": {
                "row": "lower",
                "module_type": "lower_base",
                "facades": [{
                    "kind": "door",
                    "bbox_x_pct": 5, "bbox_y_pct": 5,
                    "bbox_w_pct": 40, "bbox_h_pct": 90,
                }],
            },
            "usage": {"total_tokens": 11},
            "cost": 0.01,
        }

    def fake_factory(**kwargs):
        return fake_analyzer, object()

    monkeypatch.setattr(workbench, "make_single_request_crop_analyzer", fake_factory)
    client = TestClient(app)
    state = client.get(f"/api/recognition-workbench/runs/{run_id}").json()
    assert state["ok"] is True
    assert len(state["carcasses"]) == 6
    assert state["image_url"].endswith("/files/source_page.png")
    image_response = client.get(state["image_url"])
    assert image_response.status_code == 200
    assert image_response.headers["content-type"].startswith("image/")

    response = client.post(
        f"/api/recognition-workbench/runs/{run_id}/refine",
        json={"carcass_ids": ["C1", "C3"], "use_model": True},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert calls == ["C1", "C3"]
    assert data["refinement"]["requests"] == 2
    assert set(data["refinement"]["saved_ids"]) == {"C1", "C3"}

    # Повторное уточнение уже сохранённого корпуса не запускает модель
    # и не обрабатывает весь лист.
    calls.clear()
    response = client.post(
        f"/api/recognition-workbench/runs/{run_id}/refine",
        json={"carcass_ids": ["C1"], "use_model": True},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert calls == []
    assert data["refinement"]["requests"] == 2

    # Явное принудительное уточнение одного корпуса — ровно один запрос.
    calls.clear()
    response = client.post(
        f"/api/recognition-workbench/runs/{run_id}/refine",
        json={"carcass_ids": ["C1"], "use_model": True, "force": True},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert calls == ["C1"]
    assert data["refinement"]["requests"] == 3

    # Без модели берём сохранённые ответы: сетевых запросов нет.
    calls.clear()
    response = client.post(
        f"/api/recognition-workbench/runs/{run_id}/refine",
        json={"carcass_ids": ["C1"], "use_model": False},
    )
    assert response.status_code == 200, response.text
    assert calls == []
    assert response.json()["refinement"]["requests"] == 3


def test_web_workbench_edit_dimensions_and_three_variants(
    tmp_path, monkeypatch, price_database
):
    run_id = _make_trace(tmp_path, monkeypatch)
    client = TestClient(app)
    merged = client.post(
        f"/api/recognition-workbench/runs/{run_id}/edit",
        json={"action": "merge", "ids": ["C1", "C2"]},
    )
    assert merged.status_code == 200, merged.text
    assert len(merged.json()["carcasses"]) == 5

    dimensions = client.post(
        f"/api/recognition-workbench/runs/{run_id}/dimensions",
        json={
            "width_mm": 4600, "height_mm": 2470, "depth_mm": 600,
            "row_heights": {"lower": 820, "upper": 720, "penal": 2470},
        },
    )
    assert dimensions.status_code == 200, dimensions.text
    data = dimensions.json()
    assert data["confirmed_dimensions"] is True
    assert data["reconstruction"]["status"] == "ready"
    assert len(data["modules"]) == 5
    assert data["provenance"]["modules"]["confirmed"] >= 1

    calculated = client.post(
        f"/api/recognition-workbench/runs/{run_id}/calculate",
        json={"room_type": "kitchen", "material": "lamarty_evogloss"},
    )
    assert calculated.status_code == 200, calculated.text
    result = calculated.json()
    assert set(result["variants"]) == {"standard", "premium", "vip"}
    for variant in result["variants"].values():
        assert variant["lines"], variant
        assert variant["cost_price"] > 0
        assert variant["lines_match"] is True


def test_workbench_page_shows_image_carcasses_and_variants():
    client = TestClient(app)
    response = client.get("/recognition-workbench")
    assert response.status_code == 200
    html = response.text
    for text in (
        "исходное изображение", "Корпуса и содержимое",
        "Уточнить выбранные корпуса", "Объединить выбранные",
        "Разделить активный пополам", "Удалить активный",
        "Добавить корпус", "Подтвердить размеры",
        "Рассчитать 3 варианта",
    ):
        assert text in html
