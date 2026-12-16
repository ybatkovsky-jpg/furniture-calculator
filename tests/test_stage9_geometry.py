"""Этап 9: программная геометрия и сопоставление с ответом модели."""

from __future__ import annotations

import fitz
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.services.recognition_geometry import (
    apply_geometry_to_state,
    detect_raster_geometry,
    detect_vector_geometry,
    match_geometry_with_observation,
)
from app.services.recognition_replay import reprocess_observation
from app.services.recognition_workbench import (
    build_workbench_state,
    state_to_raw,
)
from app.services.recognition_diagnostics import RecognitionTrace
from app.web import workbench
from app.web.server import app


def _raw() -> dict:
    return {
        "zone_type": "Кухня",
        "facades": [
            {
                "zone": "lower",
                "kind": "door",
                "bbox_x_pct": 10,
                "bbox_y_pct": 10,
                "bbox_w_pct": 20,
                "bbox_h_pct": 40,
            },
            {
                "zone": "lower",
                "kind": "door",
                "bbox_x_pct": 30,
                "bbox_y_pct": 10,
                "bbox_w_pct": 20,
                "bbox_h_pct": 40,
            },
        ],
    }


def test_raster_geometry_finds_contours_and_line_cells(tmp_path):
    image_path = tmp_path / "grid.png"
    image = Image.new("RGB", (400, 300), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 40, 200, 200], outline="black", width=3)
    draw.rectangle([50, 50, 120, 190], outline="black", width=2)
    draw.rectangle([125, 50, 190, 190], outline="black", width=2)
    draw.rectangle([40, 210, 380, 280], outline="black", width=3)
    image.save(image_path)

    geometry = detect_raster_geometry(image_path)
    assert geometry["kind"] == "raster"
    assert geometry["boxes"]
    assert geometry["line_counts"]["horizontal"] > 0
    assert geometry["line_counts"]["vertical"] > 0
    assert any(
        box["source"] == "opencv_contour" for box in geometry["boxes"]
    )


def test_vector_geometry_extracts_nested_rectangles(tmp_path):
    pdf_path = tmp_path / "drawing.pdf"
    document = fitz.open()
    page = document.new_page(width=400, height=300)
    page.draw_rect(fitz.Rect(40, 40, 200, 200), color=(0, 0, 0))
    page.draw_rect(fitz.Rect(50, 50, 120, 190), color=(0, 0, 0))
    page.draw_rect(fitz.Rect(125, 50, 190, 190), color=(0, 0, 0))
    document.save(pdf_path)
    document.close()

    geometry = detect_vector_geometry(pdf_path, 0)
    assert geometry["kind"] == "vector_pdf"
    assert len(geometry["boxes"]) == 3
    roles = {box["role_guess"] for box in geometry["boxes"]}
    assert roles == {"carcass_candidate", "facade_candidate"}
    assert any(box["parent_id"] for box in geometry["boxes"])


def test_geometry_matches_model_and_proposes_missing_facade():
    raw = _raw()
    # В модели одна дверь; геометрия видит обе створки.
    raw["facades"] = raw["facades"][:1]
    raw["confirmed_carcasses"] = [{
        "id": "C1",
        "type": "lower_base",
        "zone": "lower",
        "bbox": {"x": 10, "y": 10, "w": 40, "h": 40},
    }]
    geometry = {
        "boxes": [
            {
                "id": "G1",
                "bbox_pct": {"x": 10, "y": 10, "w": 20, "h": 40},
                "source": "test",
                "area_ratio": 0.02,
            },
            {
                "id": "G2",
                "bbox_pct": {"x": 30, "y": 10, "w": 20, "h": 40},
                "source": "test",
                "area_ratio": 0.02,
            },
        ],
    }
    match = match_geometry_with_observation(geometry, raw)
    assert match["matched"]
    assert match["proposals"]
    assert all(item["origin"] == "proposed" for item in match["proposals"])

    state = build_workbench_state(raw, zone_type="Кухня")
    applied = apply_geometry_to_state(state, geometry)
    assert applied["matched"] >= 1
    children = applied["state"]["carcasses"][0]["children"]
    assert len(children) == 2
    origins = [child["origin"] for child in children]
    assert "recognized" in origins
    assert "proposed" in origins

    # Повторный запуск не создаёт дубликатов.
    again = apply_geometry_to_state(applied["state"], geometry)
    assert len(again["state"]["carcasses"][0]["children"]) == 2

    result = reprocess_observation(
        state_to_raw(applied["state"]),
        width_mm=1000,
        height_mm=None,
        depth_mm=560,
        row_heights={"lower": 820},
    )
    provenance = result["provenance"]
    # Геометрическое предложение не считается непосредственно распознанным.
    assert provenance["recognized"]["doors"] == 1
    assert provenance["proposed"]["doors"] == 1


def test_web_geometry_endpoint_adds_only_proposed_once(tmp_path, monkeypatch):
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
    geometry = {
        "kind": "raster",
        "method": "test_stub",
        "line_counts": {"horizontal": 1, "vertical": 1},
        "dimension_chains": [],
        "caution": "test",
        "boxes": [
            {
                "id": "G1",
                "bbox_pct": {"x": 10, "y": 10, "w": 20, "h": 40},
                "source": "test", "area_ratio": 0.02,
            },
            {
                "id": "G2",
                "bbox_pct": {"x": 30, "y": 10, "w": 20, "h": 40},
                "source": "test", "area_ratio": 0.02,
            },
            {
                "id": "G3",
                "bbox_pct": {"x": 10, "y": 30, "w": 40, "h": 10},
                "source": "test", "area_ratio": 0.01,
            },
        ],
    }
    monkeypatch.setattr(
        workbench, "detect_raster_geometry", lambda path: geometry
    )
    client = TestClient(app)
    url = f"/api/recognition-workbench/runs/{trace.run_id}/geometry"
    first = client.post(url, json={"add_proposals": True})
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["geometry_details"]["added"] == 1
    children = data["carcasses"][0]["children"]
    assert any(child["origin"] == "proposed" for child in children)
    assert sum(child["origin"] == "recognized" for child in children) == 2

    second = client.post(url, json={"add_proposals": True})
    assert second.status_code == 200, second.text
    assert second.json()["geometry_details"]["added"] == 0
