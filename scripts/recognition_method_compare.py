"""Сравнить однопроходный, двухпроходный и ансамблевый методы."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image

from app.services.recognition_metrics import (
    aggregate_scores,
    bbox_pct_to_pixels,
    iou,
    score_page,
)
from app.services.recognition_hybrid import refine_prediction

MANIFEST = ROOT / "docs/bazis/recognition/benchmark/BENCHMARK_30_2026-12-15.json"
RESP = ROOT / "docs/bazis/recognition/model_benchmark/responses"
OUT = (
    ROOT / "docs/bazis/recognition/model_benchmark"
    / "METHOD_COMPARISON_2026-12-16.json"
)
MODELS = (
    "openai_gpt-6-luna",
    "google_gemini-3.1-flash-lite",
    "qwen_qwen3-vl-235b-a22b-instruct",
)


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _controlled_predictions(stage: str) -> dict[str, dict[str, Any]]:
    result = {}
    for model in MODELS:
        folder = RESP / stage / model
        if not folder.is_dir():
            continue
        for path in folder.glob("*.json"):
            record = _load(path)
            if record.get("ok") and record.get("prediction"):
                result.setdefault(model, {})[record["item_id"]] = record["prediction"]
    return result


def _flatten(pred: dict, width: int, height: int) -> list[dict]:
    objects = []
    for module in pred.get("modules") or []:
        for cls, field in (
            ("door", "doors"), ("drawer", "drawers"),
            ("shelf", "shelves"), ("niche", "niches"),
            ("equipment", "equipment"),
        ):
            for child in module.get(field) or []:
                rect = bbox_pct_to_pixels(child.get("bbox_pct"), width, height)
                if rect:
                    objects.append({"class": cls, "rect": rect})
        rect = bbox_pct_to_pixels(module.get("bbox_pct"), width, height)
        if rect:
            objects.append({"class": "module", "rect": rect})
    for cls, field in (("equipment", "equipment"), ("decor", "decor")):
        for child in pred.get(field) or []:
            rect = bbox_pct_to_pixels(child.get("bbox_pct"), width, height)
            if rect:
                objects.append({"class": cls, "rect": rect})
    return objects


def _to_prediction(objects: list[dict], width: int, height: int) -> dict:
    modules = []
    for obj in objects:
        if obj["class"] != "module":
            continue
        x, y, w, h = obj["rect"]
        modules.append({
            "bbox_pct": [x / width * 100, y / height * 100,
                         w / width * 100, h / height * 100],
            "doors": [], "drawers": [], "shelves": [],
            "niches": [], "equipment": [],
        })
    for obj in objects:
        if obj["class"] == "module":
            continue
        rect = obj["rect"]
        best = None
        best_iou = 0.0
        for module in modules:
            module_rect = bbox_pct_to_pixels(module["bbox_pct"], width, height)
            overlap = iou(rect, module_rect)
            if overlap > best_iou:
                best = module
                best_iou = overlap
        if best is None or best_iou <= 0:
            continue
        field = {
            "door": "doors", "drawer": "drawers", "shelf": "shelves",
            "niche": "niches", "equipment": "equipment",
        }.get(obj["class"])
        if not field:
            continue
        x, y, w, h = rect
        best[field].append({
            "bbox_pct": [x / width * 100, y / height * 100,
                         w / width * 100, h / height * 100],
        })
    return {"modules": modules, "equipment": [], "decor": []}


def _score(prediction: dict, item: dict, width: int, height: int) -> dict:
    return score_page(
        prediction, item["labels"],
        image_width=width, image_height=height,
        measured_objects=True,
    )


def main() -> int:
    manifest = _load(MANIFEST)
    items = {
        item["id"]: item for item in manifest["items"]
        if item["kind"] == "controlled_b3d_page"
    }
    one_pass = _controlled_predictions("controlled30")
    luna_scores = []
    for item_id, item in items.items():
        with Image.open(ROOT / item["image"]) as image:
            width, height = image.size
        pred = (one_pass.get("openai_gpt-6-luna") or {}).get(item_id)
        if pred:
            luna_scores.append(_score(pred, item, width, height))
    two_pass = _controlled_predictions("twopass_probe2")
    two_scores = []
    one_scores_same = []
    for item_id, item in items.items():
        if item_id not in (two_pass.get("openai_gpt-6-luna") or {}):
            continue
        with Image.open(ROOT / item["image"]) as image:
            width, height = image.size
        two_scores.append(_score(
            two_pass["openai_gpt-6-luna"][item_id], item, width, height
        ))
        if item_id in (one_pass.get("openai_gpt-6-luna") or {}):
            one_scores_same.append(_score(
                one_pass["openai_gpt-6-luna"][item_id],
                item, width, height,
            ))
    union_scores = []
    for item_id, item in items.items():
        with Image.open(ROOT / item["image"]) as image:
            width, height = image.size
        objects = []
        for model in MODELS:
            prediction = (one_pass.get(model) or {}).get(item_id)
            if not prediction:
                continue
            for obj in _flatten(prediction, width, height):
                if any(
                    existing["class"] == obj["class"]
                    and iou(existing["rect"], obj["rect"]) >= 0.5
                    for existing in objects
                ):
                    continue
                objects.append(obj)
        union_scores.append(_score(
            _to_prediction(objects, width, height),
            item, width, height,
        ))
    hybrid_scores = []
    for item_id, item in items.items():
        prediction = (one_pass.get("openai_gpt-6-luna") or {}).get(item_id)
        if not prediction:
            continue
        with Image.open(ROOT / item["image"]) as image:
            width, height = image.size
        refined = refine_prediction(prediction, ROOT / item["image"])
        hybrid_scores.append(_score(refined, item, width, height))
    real_items = {
        item["id"]: item for item in manifest["items"]
        if item["kind"] == "real_page"
    }
    real_base_scores = []
    real_hybrid_scores = []
    real_responses = (
        RESP / "first2" / "openai_gpt-6-luna"
    )
    for item_id, item in real_items.items():
        path = real_responses / f"{item_id}.json"
        if not path.is_file():
            continue
        record = _load(path)
        if not record.get("ok") or not record.get("prediction"):
            continue
        with Image.open(ROOT / item["image"]) as image:
            width, height = image.size
        real_base_scores.append(score_page(
            record["prediction"], item["labels"],
            image_width=width, image_height=height,
            measured_objects=False,
        ))
        real_hybrid_scores.append(score_page(
            refine_prediction(record["prediction"], ROOT / item["image"]),
            item["labels"],
            image_width=width, image_height=height,
            measured_objects=False,
        ))
    payload = {
        "note": (
            "Однопроходный и ансамблевый — 20 контрольных листов; "
            "двухпроходный — пилот на 2 листах (CTRL-01/03), сравнение "
            "с однопроходным на тех же двух листах. Сетевые отказы "
            "сохранены в отчёте модели; здесь считаются успешные ответы."
        ),
        "single_pass_luna_20": aggregate_scores(luna_scores),
        "single_pass_luna_same_2": aggregate_scores(one_scores_same),
        "two_pass_luna_2": aggregate_scores(two_scores),
        "ensemble_union_3_models_20": aggregate_scores(union_scores),
        "hybrid_luna_geometry_20": aggregate_scores(hybrid_scores),
        "real_page_luna_base": aggregate_scores(real_base_scores),
        "real_page_luna_hybrid_gated": aggregate_scores(real_hybrid_scores),
    }
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    for key in (
        "single_pass_luna_20", "single_pass_luna_same_2",
        "two_pass_luna_2", "ensemble_union_3_models_20",
        "hybrid_luna_geometry_20",
    ):
        metrics = payload[key]["objects"]
        print(
            key, "pages", metrics["pages"],
            "macro", metrics["macro_f1"],
            "classes", {
                klass: row["f1"]
                for klass, row in metrics["classes"].items()
            },
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
