"""Бенчмарк двухэтапного распознавания: корпуса → увеличенные фрагменты."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image

from app.services.recognition_engine import (
    analyze_structured,
    build_prompt,
)
from app.services.recognition_metrics import (
    aggregate_scores,
    score_page,
)
from app.services.recognition_twopass import run_two_pass

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark/BENCHMARK_30_2026-12-15.json"
)
OUT_DIR = ROOT / "docs/bazis/recognition/model_benchmark"
RESPONSES = OUT_DIR / "responses"
PASS1_STAGE = {
    "real_page": "first2",
    "controlled_b3d_page": "controlled30",
}


def _slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", model)


def _load_pass1(item_id: str, model: str, kind: str) -> dict | None:
    stage = PASS1_STAGE.get(kind)
    if not stage:
        return None
    path = RESPONSES / stage / _slug(model) / f"{item_id}.json"
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("ok") and record.get("prediction"):
        return record
    return None


def run_one(
    model: str,
    item: dict[str, Any],
    stage: str,
    output_dir: Path,
) -> dict[str, Any]:
    image_path = ROOT / item["image"]
    started = time.perf_counter()
    first_record = _load_pass1(item["id"], model, item["kind"])
    trace: dict[str, Any]
    if first_record is not None:
        first_pass = first_record["prediction"]
        first_usage = first_record.get("usage") or {}
    else:
        try:
            first = analyze_structured(
                image_path, domain="drawing" if item["kind"] == "controlled_b3d_page" else "render",
                model=model, timeout=300,
            )
            first_pass = first["result"]
            first_usage = first.get("usage") or {}
        except Exception as exc:  # noqa: BLE001
            record = {
                "model": model, "item_id": item["id"],
                "kind": item["kind"], "ok": False,
                "error": f"first_pass: {exc}",
                "seconds": round(time.perf_counter() - started, 3),
                "stage": stage,
            }
            target = output_dir / _slug(model) / f"{item['id']}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
            return record
    try:
        trace = run_two_pass(
            image_path, model=model,
            domain="drawing" if item["kind"] == "controlled_b3d_page" else "render",
            first_pass=first_pass,
            crop_dir=ROOT / "temp" / "recognition_crops" / item["id"],
        )
    except Exception as exc:  # noqa: BLE001
        record = {
            "model": model, "item_id": item["id"],
            "kind": item["kind"], "ok": False,
            "error": f"two_pass: {exc}",
            "seconds": round(time.perf_counter() - started, 3),
            "stage": stage,
        }
        target = output_dir / _slug(model) / f"{item['id']}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        return record
    with Image.open(image_path) as image:
        width, height = image.size
    prediction = trace["merged"]
    usage = {"first": first_usage}
    crop_usage = [
        crop.get("usage") for crop in trace.get("crops") or []
        if crop.get("usage")
    ]
    usage["crops"] = crop_usage
    usage["cost"] = (
        float(first_usage.get("cost") or 0)
        + sum(float((u or {}).get("cost") or 0) for u in crop_usage)
    )
    score = score_page(
        prediction, item["labels"],
        image_width=width, image_height=height,
        measured_objects=bool(item["labels"].get("objects")),
    )
    failures = [
        crop for crop in trace.get("crops") or []
        if crop.get("status") != "ok"
    ]
    record = {
        "model": model, "item_id": item["id"], "kind": item["kind"],
        "ok": True, "stage": stage,
        "prediction": prediction, "score": score,
        "usage": usage, "seconds": round(time.perf_counter() - started, 3),
        "crop_failures": len(failures),
        "crops": len(trace.get("crops") or []),
        "trace": trace,
        "prompt_version": __import__(
            "app.services.recognition_cache", fromlist=["prompt_version"]
        ).prompt_version(build_prompt("drawing")),
    }
    target = output_dir / _slug(model) / f"{item['id']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--kind", default="controlled_b3d_page")
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--stage", default="twopass")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = [
        item for item in manifest["items"] if item["kind"] == args.kind
    ]
    if args.ids:
        wanted = set(args.ids)
        items = [item for item in items if item["id"] in wanted]
    output_dir = RESPONSES / args.stage
    records = []
    for model in args.models:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [
                pool.submit(run_one, model, item, args.stage, output_dir)
                for item in items
            ]
            for future in as_completed(futures):
                record = future.result()
                records.append(record)
                print(
                    model, record["item_id"],
                    "ok" if record.get("ok") else "FAIL",
                    record.get("seconds"), flush=True,
                )
    summary_models = []
    for model in args.models:
        rows = [
            record for record in records if record["model"] == model
        ]
        ok_rows = [row for row in rows if row.get("ok") and row.get("prediction")]
        scores = [row["score"] for row in ok_rows]
        summary_models.append({
            "model": model,
            "pages": len(rows),
            "ok": len(ok_rows),
            "failures": len(rows) - len(ok_rows),
            "crop_failures": sum(row.get("crop_failures", 0) for row in ok_rows),
            "seconds": round(sum(float(row.get("seconds") or 0) for row in rows), 2),
            "cost": round(sum(float((row.get("usage") or {}).get("cost") or 0) for row in ok_rows), 5),
            "metrics": aggregate_scores(scores),
        })
    summary = {
        "stage": args.stage, "kind": args.kind,
        "items": len(items), "models": summary_models,
        "note": (
            "F1 считается по объединённому предсказанию: bbox корпусов — "
            "первый проход, наполнение — второй проход. Сетевые отказы "
            "первого/второго прохода считаются отдельно."
        ),
    }
    out = OUT_DIR / f"TWOPASS_{args.stage}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:5000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
