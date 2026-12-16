"""Этап 7: привязки рядов, проекции, двухуровневый проход и передача в /sales."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.services.recognition_handoff import recognition_modules_to_sales_rows
from app.services.recognition_replay import reprocess_observation
from app.services.recognition_two_level import (
    build_crop_plan,
    run_two_level,
)
from app.services.sales_manual_order import (
    _build_modules_with_meta,
    build_modules,
    generate_module_rows,
)
from app.web.server import app

FIXTURE = Path(__file__).parent / "fixtures" / "recognition" / "e2e03_observation.json"
VALIDATION = Path(__file__).parent / "fixtures" / "recognition" / "validation_sample.json"


def _row_pair() -> dict:
    return {
        "zone_type": "Кухня",
        "facades": [
            {"zone": "lower", "kind": "door", "bbox_x_pct": 0,
             "bbox_y_pct": 60, "bbox_w_pct": 20, "bbox_h_pct": 20},
            {"zone": "upper", "kind": "door", "bbox_x_pct": 0,
             "bbox_y_pct": 10, "bbox_w_pct": 20, "bbox_h_pct": 15},
        ],
    }


def test_upper_and_lower_rows_are_not_summed_into_one_chain():
    result = reprocess_observation(
        _row_pair(), width_mm=1000, height_mm=2500, depth_mm=560,
    )
    assert result["status"] == "ready"
    widths = [module["width"] for module in result["modules"]]
    assert widths == [1000, 1000]
    assert [module["type"] for module in result["modules"]] == [
        "lower_base", "upper_base",
    ]


def test_separate_row_anchors_work_without_overall_dimensions():
    result = reprocess_observation(
        _row_pair(),
        depth_mm=560,
        row_widths={"lower": 800, "upper": 1000},
        row_heights={"lower": 820, "upper": 720},
    )
    assert result["status"] == "ready", result["unresolved"]
    assert [module["width"] for module in result["modules"]] == [800, 1000]
    assert [module["height"] for module in result["modules"]] == [820, 720]
    assert result["dimensions"]["row_widths_mm"] == {
        "lower": 800.0, "upper": 1000.0,
    }


def test_second_projection_is_not_summed_and_stays_in_draft():
    raw = {
        "zone_type": "Кухня",
        "facades": [
            {"zone": "lower", "kind": "door", "bbox_x_pct": 0,
             "bbox_y_pct": 60, "bbox_w_pct": 10, "bbox_h_pct": 20},
            {"zone": "lower", "kind": "door", "bbox_x_pct": 10,
             "bbox_y_pct": 60, "bbox_w_pct": 10, "bbox_h_pct": 20},
            {"zone": "lower", "kind": "door", "bbox_x_pct": 40,
             "bbox_y_pct": 60, "bbox_w_pct": 15, "bbox_h_pct": 20},
            {"zone": "lower", "kind": "door", "bbox_x_pct": 55,
             "bbox_y_pct": 60, "bbox_w_pct": 15, "bbox_h_pct": 20},
        ],
    }
    result = reprocess_observation(
        raw, width_mm=1200, height_mm=820, depth_mm=560,
    )
    assert result["status"] == "ready"
    assert len(result["objects"]) == 2
    assert len(result["modules"]) == 1
    assert result["modules"][0]["width"] == 1200
    statuses = sorted(obj["projection_status"] for obj in result["objects"])
    assert statuses == ["primary", "secondary"]


def test_e2e_row_heights_fix_vitrine_height_with_row_confirmation():
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    result = reprocess_observation(
        raw,
        width_mm=4600,
        height_mm=2470,
        depth_mm=600,
        row_heights={"lower": 820, "upper": 720, "penal": 2470},
        row_overrides={"C4": {"zone": "upper"}, "C5": {"zone": "upper"}},
    )
    assert result["status"] == "ready"
    assert [module["height"] for module in result["modules"]] == [
        820, 820, 820, 720, 720, 2470,
    ]
    assert all(module["height"] > 0 for module in result["modules"])


def test_two_level_offline_maps_crop_coordinates_back_and_limits_requests(tmp_path):
    image = tmp_path / "drawing.png"
    Image.new("RGB", (400, 300), "white").save(image)
    raw = {
        "zone_type": "Кухня",
        "facades": [
            {"zone": "lower", "kind": "door", "bbox_x_pct": 10,
             "bbox_y_pct": 40, "bbox_w_pct": 20, "bbox_h_pct": 30},
            {"zone": "lower", "kind": "door", "bbox_x_pct": 60,
             "bbox_y_pct": 10, "bbox_w_pct": 20, "bbox_h_pct": 25},
        ],
    }
    plan = build_crop_plan(image, raw, tmp_path / "crops")
    assert len(plan) == 2
    calls: list[str] = []

    async def fake_analyzer(crop_path: Path, crop):
        calls.append(crop.id)
        if crop.id == "C1":
            return {
                "result": {
                    "row": "lower",
                    "module_type": "lower_base",
                    "facades": [
                        {"kind": "door", "bbox_x_pct": 5, "bbox_y_pct": 5,
                         "bbox_w_pct": 40, "bbox_h_pct": 90},
                        {"kind": "door", "bbox_x_pct": 55, "bbox_y_pct": 5,
                         "bbox_w_pct": 40, "bbox_h_pct": 90},
                    ],
                },
                "usage": {"total_tokens": 100},
                "cost": 0.01,
            }
        return {
            "result": {
                "row": "upper",
                "module_type": "upper_glass",
                "facades": [
                    {"kind": "glass", "bbox_x_pct": 5, "bbox_y_pct": 5,
                     "bbox_w_pct": 90, "bbox_h_pct": 90},
                ],
            },
            "usage": {"total_tokens": 100},
            "cost": 0.01,
        }

    limited = asyncio.run(run_two_level(
        image, raw, crop_analyzer=fake_analyzer,
        work_dir=tmp_path / "crops-limited", max_requests=1,
    ))
    assert limited["requests"] == 1
    assert len(calls) == 1
    assert limited["max_requests"] == 2
    assert limited["raw_observation"]["two_level_sources"] == [
        {"id": "C1", "used_pass2": True, "source": "pass2", "children": 2},
        {"id": "C2", "used_pass2": False, "source": "pass1", "children": 1},
    ]

    calls.clear()
    result = asyncio.run(run_two_level(
        image, raw, crop_analyzer=fake_analyzer,
        work_dir=tmp_path / "crops-all",
    ))
    assert result["requests"] == 2
    assert result["total_tokens"] == 200
    assert result["cost"] == 0.02
    merged = result["raw_observation"]
    # Дочери второго прохода не выходят за подтверждённый bbox корпуса.
    c1_children = [item for item in merged["facades"] if item.get("carcass_id") == "C1"]
    assert len(c1_children) == 2
    assert all(10.0 <= item["bbox_x_pct"] <= 30.0 for item in c1_children)
    assert all(40.0 <= item["bbox_y_pct"] <= 70.0 for item in c1_children)
    assert all(item["zone"] == "lower" for item in c1_children)
    assert all(item["zone"] == "upper" for item in merged["facades"] if item.get("carcass_id") == "C2")


def _recognized_module_with_children() -> dict:
    return {
        "type": "lower_base",
        "width": 800,
        "height": 820,
        "depth": 560,
        "handle_mode": "gola",
        "has_glass": False,
        "sales_explicit_shelves": False,
        "shelves": 0,
        "facades": {"count": 2, "type": "doors"},
        "drawers": {"count": 2},
        "children": [
            {"kind": "door", "width_mm": 300, "height_mm": 820,
             "opening": "lift", "is_glass": False},
            {"kind": "glass", "width_mm": 300, "height_mm": 820,
             "is_glass": True},
            {"kind": "drawer", "drawer_count": 2, "width_mm": 500,
             "height_mm": 200},
            {"kind": "niche", "width_mm": 200, "height_mm": 820},
            {"kind": "appliance", "width_mm": 600, "height_mm": 700},
        ],
    }


def test_handoff_preserves_fronts_glass_niches_appliances_and_opening():
    rows = recognition_modules_to_sales_rows([_recognized_module_with_children()])
    assert len(rows) == 1
    row = rows[0]
    assert row["opening"] == "gola"
    assert "shelves" not in row
    kinds = [front["kind"] for front in row["fronts"]]
    assert kinds == ["lift", "hinged", "drawer", "drawer", "open", "appliance"]
    assert row["fronts"][1]["material"] == "glass"
    assert row["fronts"][0]["opening"] == "lift"
    assert row["niches"] == 1
    assert row["appliances"] == 1
    assert row["width"] == 800

    modules, _room, _warnings = _build_modules_with_meta({
        "room_type": "kitchen",
        "modules": [row],
    })
    module = modules[0]
    assert [front["kind"] for front in module["fronts"]] == kinds
    assert "shelves" not in module
    assert module["handle_mode"] == "gola"


def test_mixed_manual_module_does_not_get_unconfirmed_180_mm():
    payload = {
        "room_type": "kitchen",
        "overall": {
            "width": 600,
            "lower_count": 1,
            "lower_width": 600,
            "lower_height": 820,
            "lower_depth": 560,
            "doors_lower": 2,
            "drawers_lower": 2,
        },
    }
    rows, _warnings = generate_module_rows(payload)
    assert "drawer_stack_height" not in rows[0]
    with pytest.raises(ValueError, match="высота блока ящиков"):
        build_modules({"room_type": "kitchen", "modules": rows})


def test_unknown_shelves_are_not_sent_as_zero():
    module = _recognized_module_with_children()
    rows = recognition_modules_to_sales_rows([module])
    assert "shelves" not in rows[0]
    modules, _room, _warnings = _build_modules_with_meta({
        "room_type": "kitchen",
        "modules": rows,
    })
    assert "shelves" not in modules[0]


def test_sales_quote_api_keeps_explicit_fronts_and_unknown_shelves(price_database):
    rows = recognition_modules_to_sales_rows([_recognized_module_with_children()])
    response = TestClient(app).post("/api/sales/quote", json={
        "room_type": "kitchen",
        "material": "lamarty_evogloss",
        "modules": rows,
    })
    assert response.status_code == 200, response.text
    variant = response.json()["variants"]["standard"]
    module = variant["modules"][0]
    assert [front["kind"] for front in module["fronts"]] == [
        "lift", "hinged", "drawer", "drawer", "open", "appliance",
    ]
    assert module["fronts"][1]["material"] == "glass"
    assert module["handle_mode"] == "gola"
    assert "shelves" not in module
    assert "M1" in variant["shelves_unknown"]


def test_independent_validation_sample_has_labeled_object_bounds():
    data = json.loads(VALIDATION.read_text(encoding="utf-8"))
    samples = data["samples"]
    assert len(samples) == 5
    assert all(sample["id"] != "E2E-03" for sample in samples)
    for sample in samples:
        assert sample["objects"], sample["id"]
        assert sample["fronts"], sample["id"]
        for item in [*sample["objects"], *sample["fronts"]]:
            bbox = item["bbox_pct"]
            assert bbox["x"] >= 0 and bbox["y"] >= 0, (sample["id"], item)
            assert bbox["x"] + bbox["w"] <= 100.5, (sample["id"], item)
            assert bbox["y"] + bbox["h"] <= 100.5, (sample["id"], item)
            assert bbox["w"] > 0 and bbox["h"] > 0
        # Каждый фасад лежит внутри своего корпуса (с допуском на рамку).
        objects = {item["id"]: item for item in sample["objects"]}
        for front in sample["fronts"]:
            bbox = front["bbox_pct"]
            parent = objects[front["module_id"]]["bbox_pct"]
            assert bbox["x"] >= parent["x"] - 0.5, (sample["id"], front)
            assert bbox["x"] + bbox["w"] <= parent["x"] + parent["w"] + 0.5
            assert bbox["y"] >= parent["y"] - 0.5
            assert bbox["y"] + bbox["h"] <= parent["y"] + parent["h"] + 0.5
