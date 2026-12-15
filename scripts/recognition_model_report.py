"""Сводный отчёт сравнительных испытаний моделей распознавания."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image

from app.services.recognition_metrics import aggregate_scores, score_page

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark/BENCHMARK_30_2026-12-15.json"
)
STAGES = {
    "real_page": ROOT / "docs/bazis/recognition/model_benchmark/responses/first2",
    "controlled_b3d_page": (
        ROOT / "docs/bazis/recognition/model_benchmark/responses/controlled30"
    ),
}
OUT = (
    ROOT / "docs/bazis/recognition/model_benchmark"
    "/MODEL_COMPARISON_2026-12-16.json"
)


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = {item["id"]: item for item in manifest["items"]}
    models: dict[str, dict] = {}
    for kind, stage_dir in STAGES.items():
        if not stage_dir.is_dir():
            continue
        for model_dir in sorted(stage_dir.iterdir()):
            scores = []
            all_scores = []
            failures = 0
            seconds = 0.0
            cost = 0.0
            for path in sorted(model_dir.glob("*.json")):
                record = json.loads(path.read_text(encoding="utf-8"))
                seconds += float(record.get("seconds") or 0)
                cost += float((record.get("usage") or {}).get("cost") or 0)
                if not record.get("ok") or not record.get("prediction"):
                    failures += 1
                    item = items.get(record.get("item_id"))
                    if item and item["kind"] == kind:
                        with Image.open(ROOT / item["image"]) as image:
                            width, height = image.size
                        all_scores.append(score_page(
                            {"modules": []},
                            item["labels"],
                            image_width=width,
                            image_height=height,
                            measured_objects=bool(
                                item["labels"].get("objects")
                            ),
                        ))
                    continue
                item = items.get(record.get("item_id"))
                if not item:
                    continue
                if item["kind"] != kind:
                    continue
                with Image.open(ROOT / item["image"]) as image:
                    width, height = image.size
                score = score_page(
                    record["prediction"],
                    item["labels"],
                    image_width=width,
                    image_height=height,
                    measured_objects=bool(
                        item["labels"].get("objects")
                    ),
                )
                scores.append(score)
                all_scores.append(score)
            aggregate = aggregate_scores(scores)
            aggregate_all = aggregate_scores(all_scores)
            entry = models.setdefault(model_dir.name, {
                "real": None, "controlled": None,
            })
            entry["real" if kind == "real_page" else "controlled"] = {
                "pages": len(scores),
                "failures": failures,
                "coverage_success": round(
                    len(scores) / max(1, len(scores) + failures), 4
                ),
                "seconds": round(seconds, 2),
                "cost": round(cost, 5),
                "metrics": aggregate,
                "metrics_with_failures": aggregate_all,
            }
    def controlled_f1(name: str) -> float:
        value = (
            (models[name].get("controlled") or {})
            .get("metrics", {})
            .get("objects", {})
            .get("macro_f1", 0.0)
        )
        return float(value or 0.0)

    ranking = sorted(
        models,
        key=lambda name: (
            -controlled_f1(name),
            name,
        ),
    )
    payload = {
        "benchmark": str(MANIFEST.relative_to(ROOT)),
        "ranking_by_controlled_object_f1": ranking,
        "models": models,
        "selected": {
            "primary": "openai/gpt-6-luna",
            "reserve": "google/gemini-3.1-flash-lite",
            "door_verifier": "qwen/qwen3-vl-235b-a22b-instruct",
        },
        "notes": (
            "Метрики real и controlled разделены. На реальных страницах нет "
            "bbox-разметки объектов; там считаются только количества, ширина "
            "и материалы. F1 объектов считается по 20 контрольным листам."
        ),
    }
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
