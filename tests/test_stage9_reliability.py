"""Этап 9: сохранение ручных правок, геометрии и лимиты платных запросов."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.services.recognition_budget import (
    DuplicateRecognitionError,
    RecognitionBudgetExceeded,
    complete,
    reserve,
    snapshot,
)
from app.services.recognition_diagnostics import RecognitionTrace
from app.services.recognition_workbench import (
    apply_edit,
    build_workbench_state,
    state_to_raw,
    update_children_from_merged,
)
from app.web.server import app

FIXTURE = (
    Path(__file__).parent / "fixtures" / "recognition" / "e2e03_observation.json"
)


def _raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_manual_child_geometry_and_origin_survive_refine():
    state = build_workbench_state(_raw(), zone_type="Кухня")
    first_child = state["carcasses"][0]["children"][0]
    child_id = first_child["source_index"]
    edited = apply_edit(state, {
        "action": "edit_child",
        "carcass_id": "C1",
        "child_id": child_id,
        "changes": {
            "kind": "glass",
            "bbox_pct": {"x": 5, "y": 60, "w": 6, "h": 21},
        },
    })
    saved_child = next(
        child
        for child in edited["carcasses"][0]["children"]
        if child["source_index"] == child_id
    )
    assert saved_child["origin"] == "confirmed"
    assert saved_child["kind"] == "glass"
    assert saved_child["bbox_pct"] == {
        "x": 5.0, "y": 60.0, "w": 6.0, "h": 21.0,
    }
    # Геометрия и происхождение переживают сборку наблюдения.
    raw = state_to_raw(edited)
    item = next(
        facade for facade in raw["facades"]
        if facade.get("source_index") == child_id
    )
    assert item["origin"] == "confirmed"
    assert item["kind"] == "glass"
    assert item["bbox_x_pct"] == 5.0

    # Второй проход вернул другую дверь — ручной фасад не перетёрт.
    merged = {
        "facades": [{
            "carcass_id": "C1",
            "kind": "door",
            "bbox_x_pct": 6,
            "bbox_y_pct": 61,
            "bbox_w_pct": 5,
            "bbox_h_pct": 20,
            "origin": "recognized",
        }],
    }
    updated = update_children_from_merged(edited, merged, ["C1"])
    assert updated == ["C1"]
    children = edited["carcasses"][0]["children"]
    preserved = next(
        child for child in children
        if child["source_index"] == child_id
    )
    assert preserved["origin"] == "confirmed"
    assert preserved["kind"] == "glass"
    assert preserved["bbox_pct"]["x"] == 5.0
    assert len(children) == 2  # ручной + новый от второго прохода


def test_manual_geometry_survives_split_and_merge():
    state = build_workbench_state(_raw(), zone_type="Кухня")
    source_ids = {
        child["source_index"]
        for carcass in state["carcasses"]
        for child in carcass["children"]
    }
    split = apply_edit(state, {"action": "split", "id": "C1"})
    split_ids = [
        child["source_index"]
        for carcass in split["carcasses"]
        for child in carcass["children"]
    ]
    assert set(split_ids) == source_ids
    assert all(child["bbox_pct"]["w"] > 0 for child in split["carcasses"][0]["children"])

    merged = apply_edit(state, {"action": "merge", "ids": ["C1", "C2"]})
    merged_ids = [
        child["source_index"]
        for child in merged["carcasses"][0]["children"]
    ]
    assert len(merged_ids) == 3
    assert len(set(merged_ids)) == 3
    assert all(
        child["bbox_pct"]["w"] > 0
        for child in merged["carcasses"][0]["children"]
    )


def test_budget_blocks_duplicate_and_over_limit(tmp_path):
    base = tmp_path / "project"
    reservation = reserve(
        base, "project:P1", "analyze:page:0:abc", limit=2,
        metadata={"kind": "analyze"},
    )
    with pytest.raises(DuplicateRecognitionError):
        reserve(base, "project:P1", "analyze:page:0:abc", limit=2)
    done = complete(reservation, success=True, requests=1)
    assert done["used"] == 1
    with pytest.raises(DuplicateRecognitionError):
        reserve(base, "project:P1", "analyze:page:0:abc", limit=2)
    # Осознанный force разрешён, но лимит всё равно соблюдается.
    second = reserve(
        base, "project:P1", "analyze:page:0:abc", limit=2,
        block_completed=False,
    )
    with pytest.raises(RecognitionBudgetExceeded):
        reserve(base, "project:P1", "analyze:page:1:def", limit=2)
    complete(second, success=False, requests=0)
    assert snapshot(base, "project:P1", limit=2)["remaining"] == 1


def test_budget_refunds_unused_reserved_units(tmp_path):
    base = tmp_path / "project"
    reservation = reserve(
        base, "project:P1", "refine:run:selected", limit=5, units=3,
    )
    result = complete(
        reservation, success=True, requests=1, tokens=100, cost=0.5,
    )
    assert result["used"] == 1
    assert result["tokens"] == 100
    assert result["cost"] == 0.5


def _make_trace(tmp_path, monkeypatch) -> str:
    image = tmp_path / "drawing.png"
    Image.new("RGB", (400, 300), "white").save(image)
    monkeypatch.setattr(
        "app.services.recognition_diagnostics.TRACE_DIR",
        tmp_path / "traces",
    )
    trace = RecognitionTrace(
        source_path=image,
        original_name=image.name,
        base_dir=tmp_path / "traces",
    )
    trace.save_json(_raw(), "parsed_response.json")
    trace.finalize(
        modules=[], meta={"total_width_mm": 0}, status="completed",
        zone_type="Кухня",
    )
    return trace.run_id


def test_web_refine_preserves_manual_edit_and_repeats_cheaply(
    tmp_path, monkeypatch
):
    from app.web import workbench

    run_id = _make_trace(tmp_path, monkeypatch)
    client = TestClient(app)
    state = client.get(
        f"/api/recognition-workbench/runs/{run_id}"
    ).json()
    child_id = state["carcasses"][0]["children"][0]["source_index"]
    edited = client.post(
        f"/api/recognition-workbench/runs/{run_id}/edit",
        json={
            "action": "edit_child",
            "carcass_id": "C1",
            "child_id": child_id,
            "changes": {
                "kind": "drawer",
                "bbox_pct": {"x": 5, "y": 61, "w": 6, "h": 10},
                "drawer_count": 2,
            },
        },
    )
    assert edited.status_code == 200, edited.text

    calls: list[str] = []

    async def fake_analyzer(crop_path, crop):
        calls.append(crop.id)
        return {
            "result": {
                "row": "lower",
                "module_type": "lower_base",
                "facades": [{
                    "kind": "door",
                    "bbox_x_pct": 10, "bbox_y_pct": 10,
                    "bbox_w_pct": 30, "bbox_h_pct": 80,
                }],
            },
        }

    monkeypatch.setattr(
        workbench,
        "make_single_request_crop_analyzer",
        lambda **kwargs: (fake_analyzer, object()),
    )
    refined = client.post(
        f"/api/recognition-workbench/runs/{run_id}/refine",
        json={"carcass_ids": ["C1"], "use_model": True, "force": True},
    )
    assert refined.status_code == 200, refined.text
    assert calls == ["C1"]
    data = refined.json()
    manual = next(
        child
        for child in data["carcasses"][0]["children"]
        if child["source_index"] == child_id
    )
    assert manual["origin"] == "confirmed"
    assert manual["kind"] == "drawer"
    assert manual["drawer_count"] == 2
    assert manual["bbox_pct"]["h"] == 10.0


def test_web_refine_preserves_manual_module_edits(tmp_path, monkeypatch):
    from app.web import workbench

    run_id = _make_trace(tmp_path, monkeypatch)
    client = TestClient(app)
    dimensions = client.post(
        f"/api/recognition-workbench/runs/{run_id}/dimensions",
        json={
            "width_mm": 4600, "height_mm": 2470, "depth_mm": 600,
            "row_heights": {"lower": 820, "upper": 720, "penal": 2470},
        },
    )
    assert dimensions.status_code == 200, dimensions.text
    modules = dimensions.json()["modules"]
    assert modules
    modules[0]["width"] = 777
    saved = client.post(
        f"/api/recognition-workbench/runs/{run_id}/modules",
        json={"modules": modules},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["modules_edited"] is True

    async def fake_analyzer(crop_path, crop):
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
        }

    monkeypatch.setattr(
        workbench,
        "make_single_request_crop_analyzer",
        lambda **kwargs: (fake_analyzer, object()),
    )
    refined = client.post(
        f"/api/recognition-workbench/runs/{run_id}/refine",
        json={"carcass_ids": ["C1"], "use_model": True, "force": True},
    )
    assert refined.status_code == 200, refined.text
    data = refined.json()
    assert data["modules_edited"] is True
    assert data["modules"][0]["width"] == 777


def test_project_analyze_has_per_project_limit_and_duplicate_guard(
    tmp_path, monkeypatch
):
    import io

    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")
    monkeypatch.setattr(server, "default_materials", lambda: ({}, {}))
    monkeypatch.setattr(server, "load_price_book_sync", lambda *a, **k: {})
    monkeypatch.setattr(
        server.settings, "recognition_paid_requests_limit", 1
    )

    async def no_save(quote_id, data):
        return False

    async def fake_status(project_id, status):
        return True

    async def fake_analyze(image_path, **kwargs):
        return {
            "ok": True,
            "diagnostics_run_id": "run-test",
            "needs_manager_review": False,
            "quote_id": "quote-test",
            "modules": [],
        }

    monkeypatch.setattr(server, "save_web_quote", no_save)
    monkeypatch.setattr(server, "set_project_status", fake_status)
    monkeypatch.setattr(server, "_analyze_image_path", fake_analyze)

    image = io.BytesIO()
    Image.new("RGB", (80, 60), "white").save(image, format="PNG")
    client = TestClient(app)
    imported = client.post(
        "/api/projects/import",
        files={"file": ("план.png", image.getvalue(), "image/png")},
    ).json()
    first = client.post(
        f"/api/projects/{imported['project_id']}/analyze",
        json={"page_index": 0},
    )
    assert first.status_code == 200, first.text
    duplicate = client.post(
        f"/api/projects/{imported['project_id']}/analyze",
        json={"page_index": 0},
    )
    assert duplicate.status_code == 409
    forced = client.post(
        f"/api/projects/{imported['project_id']}/analyze",
        json={"page_index": 0, "force": True},
    )
    assert forced.status_code == 429
    assert "Лимит" in forced.json()["detail"]
