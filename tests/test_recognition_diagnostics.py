"""Трассировка распознавания: сохранение артефактов и разметки."""

from __future__ import annotations

import json

from PIL import Image

from app.services import recognition_diagnostics as diagnostics
from app.services.recognition_diagnostics import (
    RecognitionTrace,
    list_runs,
    load_run,
    run_directory,
)


def test_trace_saves_all_required_artifacts(tmp_path, monkeypatch):
    source = tmp_path / "drawing.png"
    Image.new("RGB", (120, 80), "white").save(source)
    monkeypatch.setattr(diagnostics, "TRACE_DIR", tmp_path / "traces")
    trace = RecognitionTrace(
        source_path=source,
        original_name=source.name,
        project_id="P1",
        page_index=0,
        base_dir=tmp_path / "traces",
    )
    trace.begin_pass(None)
    trace.set_prompt("ПОЛНЫЙ ПРОМПТ", version="test")
    trace.stage(
        "parse_response",
        raw_facades=[
            {
                "zone": "lower", "kind": "door",
                "bbox_x_pct": 10, "bbox_y_pct": 20,
                "bbox_w_pct": 20, "bbox_h_pct": 50,
            },
            {
                "zone": "lower", "kind": "drawer",
                "bbox_x_pct": 40, "bbox_y_pct": 20,
                "bbox_w_pct": 20, "bbox_h_pct": 50,
            },
        ],
        total_width_mm=1800,
    )
    trace.exclude(
        "facades_to_modules",
        "элемент не является дверью",
        {"zone": "lower", "kind": "drawer", "bbox_x_pct": 40},
    )
    trace.record_api_request(
        provider="test", model="model-x", url="http://example.invalid",
        attempt=0,
        body={
            "model": "model-x",
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "ПОЛНЫЙ ПРОМПТ"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64,AAAA"},
                    },
                ],
            }],
        },
    )
    trace.record_api_response(
        index=1, provider="test", model="model-x", status_code=200,
        raw_body={"choices": [{"message": {"content": "{\"facades\":[]}"}}]},
        text='{"facades":[]}', usage={"total_tokens": 10, "cost": 0.5},
        elapsed_s=1.2,
    )
    trace.save_image(Image.new("RGB", (30, 30), "white"), "processed.jpg")
    trace.finalize(
        modules=[{
            "type": "lower_base", "width": 600, "height": 820,
            "bbox": {"x": 10, "y": 20, "w": 20, "h": 50, "complete": True},
        }],
        meta={"total_width_mm": 1800},
        confidence="high",
    )

    data = load_run(trace.run_id, tmp_path / "traces")
    assert data is not None
    assert data["status"] == "completed"
    assert data["prompt"] == "ПОЛНЫЙ ПРОМПТ"
    assert data["source_document"] is None
    assert data["model"] == "model-x"
    assert data["elapsed_s"] is not None
    assert data["cost"] == 0.5
    assert data["final_modules"]
    assert data["events"]
    assert data["overlay"]["ok"] is True
    files = [
        path.relative_to(run_directory(trace.run_id, tmp_path / "traces"))
        .as_posix()
        for path in run_directory(trace.run_id, tmp_path / "traces")
        .rglob("*") if path.is_file()
    ]
    for required in (
        "trace.json", "files/prompt.txt", "files/source_page.png",
        "images/final_overlay.jpg", "images/processed.jpg",
        "files/api_01_request.json", "files/api_01_response.json",
        "files/api_01_raw_response.txt",
    ):
        assert required in files
    request = json.loads(
        (run_directory(trace.run_id, tmp_path / "traces")
         / "files/api_01_request.json").read_text(encoding="utf-8")
    )
    assert "base64,AAAA" not in json.dumps(request)

    assert [row["run_id"] for row in list_runs(tmp_path / "traces")] == [
        trace.run_id
    ]


def test_run_directory_rejects_traversal(tmp_path):
    assert run_directory("../escape", tmp_path) is None
    assert run_directory("..", tmp_path) is None
