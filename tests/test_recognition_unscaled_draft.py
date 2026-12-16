"""Keep unscaled model observations separate from metric module geometry."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from app.services import image_analyzer
from app.services.recognition_diagnostics import RecognitionTrace, load_run
from app.services.recognition_draft import build_unscaled_draft, confirmed_width


def _observation():
    return {
        "total_width_mm": 0,
        "zone_type": "Кухня",
        "facades": [
            {"zone": "lower", "kind": kind, "bbox_x_pct": 5 + i * 20,
             "bbox_y_pct": 20, "bbox_w_pct": 15, "bbox_h_pct": 50}
            for i, kind in enumerate(("door", "drawer", "niche"))
        ],
        "modules": [{"type": "lower_base", "width": 600}],
        "notes": "Три наблюдения, границы корпусов не подтверждены",
    }


def test_unscaled_draft_preserves_observations_without_inventing_dimensions():
    source = _observation()
    draft = build_unscaled_draft(source)
    assert draft["observation_count"] == 3
    assert draft["module_candidate_count"] == 1
    assert draft["total_width_mm"] is None
    assert draft["can_issue_kp"] is False
    assert draft["observations_are_not_modules"] is True
    assert draft["raw_observation"] == source
    draft["observations"][0]["kind"] = "changed"
    assert source["facades"][0]["kind"] == "door"


@pytest.mark.parametrize("value", [None, 0, -1, True, "nan", float("inf"), "unknown"])
def test_invalid_width_never_becomes_scale_anchor(value):
    assert confirmed_width(value) is None


def test_analyze_page_no_width_returns_draft_and_overlay(tmp_path, monkeypatch):
    image = tmp_path / "drawing.png"
    Image.new("RGB", (200, 150), "white").save(image)
    source = _observation()
    analyzer = image_analyzer.GeminiImageAnalyzer()
    trace = RecognitionTrace(source_path=image, base_dir=tmp_path / "traces")

    async def get_client():
        return object()

    async def request(*args, **kwargs):
        return json.dumps(source, ensure_ascii=False)

    def unexpected_scale(*args, **kwargs):
        pytest.fail("Unknown width must not trigger metric scaling")

    monkeypatch.setattr(analyzer, "_get_client", get_client)
    monkeypatch.setattr(analyzer, "_unified_request", request)
    monkeypatch.setattr(image_analyzer.recognition_cache, "load", lambda *a: None)
    monkeypatch.setattr(image_analyzer.image_prep, "assess", lambda *a: SimpleNamespace(
        flags=[], skew_deg=0, ok=True,
    ))
    monkeypatch.setattr(image_analyzer, "calculate_scaled_facades", unexpected_scale)
    modules, _, _, _, meta = asyncio.run(
        analyzer.analyze_page(image, return_meta=True, trace=trace)
    )
    assert modules == []
    assert meta["recognition_status"] == "needs_dimensions"
    assert meta["unscaled_draft"]["raw_observation"] == source
    assert meta["critical"] is True
    trace.finalize(modules=[], meta=meta, status="needs_dimensions")
    stored = load_run(trace.run_id, tmp_path / "traces")
    assert stored["overlay"]["ok"] is True
    assert stored["final_meta"]["unscaled_draft"]["observation_count"] == 3
