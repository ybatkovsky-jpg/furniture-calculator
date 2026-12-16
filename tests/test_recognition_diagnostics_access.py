"""Доступ к диагностическим трассам и повторная обработка без модели."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.services import recognition_diagnostics as diagnostics
from app.web import server


@pytest.fixture(autouse=True)
def _managers(monkeypatch, tmp_path):
    monkeypatch.setattr(diagnostics, "TRACE_DIR", tmp_path)
    monkeypatch.setattr(server.settings, "web_managers", json.dumps({
        "alice": "alice-token", "bob": "bob-token",
    }))
    monkeypatch.setattr(server.settings, "web_technologists", json.dumps({
        "tech": "tech-token",
    }))
    monkeypatch.setattr(server.settings, "web_manager_token", "")
    monkeypatch.setattr(server.settings, "web_session_secret", "trace-test-secret")
    monkeypatch.setattr(server.settings, "environment", "dev")


def _make_trace(tmp_path, run_id: str, owner: str | None, *, raw: dict | None = None):
    image = tmp_path / f"{run_id}.png"
    Image.new("RGB", (120, 80), "white").save(image)
    trace = diagnostics.RecognitionTrace(
        run_id=run_id,
        source_path=image,
        owner=owner,
        base_dir=tmp_path,
    )
    trace.begin_pass(None)
    observation = raw or {
        "zone_type": "Кухня",
        "total_width_mm": 0,
        "facades": [{
            "zone": "lower", "kind": "door",
            "bbox_x_pct": 10, "bbox_w_pct": 20,
            "bbox_y_pct": 40, "bbox_h_pct": 25,
        }],
    }
    trace.stage(
        "parse_response",
        raw_facades=observation.get("facades") or [],
        total_width_mm=0,
    )
    trace.save_json(observation, "parsed_response.json")
    trace.finalize(
        modules=[],
        meta={"recognition_status": "needs_dimensions", "unscaled_draft": {}},
        status="needs_dimensions",
    )
    return observation


def _login(token: str) -> TestClient:
    # В prod cookie Secure, поэтому тестовый клиент ходит по HTTPS.
    client = TestClient(server.app, base_url="https://testserver")
    response = client.post("/api/session", json={"token": token})
    assert response.status_code == 200
    return client


def test_unauthenticated_cannot_access_traces(tmp_path):
    _make_trace(tmp_path, "run-alice", "alice")
    client = TestClient(server.app)
    assert client.get("/api/recognition-diagnostics/runs").status_code == 401
    assert client.get("/api/recognition-diagnostics/runs/run-alice").status_code == 401
    assert client.get(
        "/recognition-diagnostics/runs/run-alice/files/source_page.png"
    ).status_code == 401


def test_manager_sees_only_own_traces_and_files(tmp_path):
    _make_trace(tmp_path, "run-alice", "alice")
    _make_trace(tmp_path, "run-bob", "bob")
    alice = _login("alice-token")
    bob = _login("bob-token")

    runs = alice.get("/api/recognition-diagnostics/runs")
    assert runs.status_code == 200
    assert [run["run_id"] for run in runs.json()["runs"]] == ["run-alice"]
    assert alice.get("/api/recognition-diagnostics/runs/run-alice").status_code == 200
    assert bob.get("/api/recognition-diagnostics/runs/run-alice").status_code == 403
    assert bob.get(
        "/recognition-diagnostics/runs/run-alice/files/files/source_page.png"
    ).status_code == 403
    assert alice.get(
        "/recognition-diagnostics/runs/run-alice/files/files/source_page.png"
    ).status_code == 200
    # Path traversal и чужой файл остаются запрещены.
    assert alice.get(
        "/recognition-diagnostics/runs/run-alice/files/../../run-bob/trace.json"
    ).status_code in {403, 404}


def test_technologist_sees_all_traces(tmp_path):
    _make_trace(tmp_path, "run-alice", "alice")
    _make_trace(tmp_path, "run-bob", "bob")
    tech = _login("tech-token")
    runs = tech.get("/api/recognition-diagnostics/runs")
    assert runs.status_code == 200
    assert {run["run_id"] for run in runs.json()["runs"]} == {
        "run-alice", "run-bob",
    }
    assert tech.get("/api/recognition-diagnostics/runs/run-bob").status_code == 200


def test_legacy_trace_without_owner_is_closed_in_production(monkeypatch, tmp_path):
    monkeypatch.setattr(server.settings, "environment", "prod")
    _make_trace(tmp_path, "legacy", None)
    alice = _login("alice-token")
    tech = _login("tech-token")
    assert alice.get("/api/recognition-diagnostics/runs/legacy").status_code == 403
    assert alice.get("/api/recognition-diagnostics/runs").json()["runs"] == []
    assert tech.get("/api/recognition-diagnostics/runs/legacy").status_code == 200


def test_reprocess_uses_saved_observation_without_model(tmp_path):
    _make_trace(tmp_path, "run-alice", "alice")
    alice = _login("alice-token")
    response = alice.post(
        "/api/recognition-diagnostics/runs/run-alice/reprocess",
        json={"width_mm": 600, "height_mm": 850, "depth_mm": 560},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "ready"
    assert data["modules"][0]["width"] == pytest.approx(600, abs=1)
    assert data["modules"][0]["children"][0]["index"] == 1
    assert (tmp_path / "run-alice" / "files" / "reprocessed.json").is_file()

    # Без размеров возвращаются наблюдаемые объекты, а не выдуманные мм.
    incomplete = alice.post(
        "/api/recognition-diagnostics/runs/run-alice/reprocess",
        json={},
    )
    assert incomplete.status_code == 200
    assert incomplete.json()["status"] == "needs_dimensions"
    assert incomplete.json()["modules"] == []
    assert len(incomplete.json()["objects"]) == 1


def test_other_manager_cannot_reprocess_foreign_trace(tmp_path):
    _make_trace(tmp_path, "run-alice", "alice")
    bob = _login("bob-token")
    response = bob.post(
        "/api/recognition-diagnostics/runs/run-alice/reprocess",
        json={"width_mm": 600, "height_mm": 850, "depth_mm": 560},
    )
    assert response.status_code == 403
