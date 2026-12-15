"""Grounding DINO + SAM2: мебельный словарь, пороги, время и F1."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_metrics import match_boxes, iou

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark/BENCHMARK_30_2026-12-15.json"
)
OUT_DIR = ROOT / "docs/bazis/recognition/model_benchmark"
PROMPTS = {
    "base": (
        "cabinet. cabinet door. drawer. shelf. niche. countertop. "
        "appliance. handle."
    ),
    "furniture_synonyms": (
        "cabinet body. base cabinet. wall cabinet. tall cabinet. wardrobe. "
        "cabinet door. drawer front. shelf. niche. countertop. plinth. "
        "decorative panel. furniture handle. built-in appliance. sink."
    ),
}
LABEL_MAP = (
    ("cabinet door", "door"),
    ("door", "door"),
    ("drawer", "drawer"),
    ("shelf", "shelf"),
    ("niche", "niche"),
    ("appliance", "equipment"),
    ("sink", "equipment"),
    ("oven", "equipment"),
    ("fridge", "equipment"),
    ("countertop", "module"),
    ("plinth", "decor"),
    ("handle", "decor"),
    ("decorative panel", "decor"),
    ("cabinet body", "module"),
    ("base cabinet", "module"),
    ("wall cabinet", "module"),
    ("tall cabinet", "module"),
    ("wardrobe", "module"),
    ("cabinet", "module"),
)


def _class_for(label: str) -> str | None:
    text = str(label or "").casefold()
    for needle, mapped in LABEL_MAP:
        if needle in text:
            return mapped
    return None


def _score(
    predicted: list[dict[str, Any]],
    labels: dict[str, Any],
) -> dict[str, Any]:
    expected = []
    for item in labels.get("objects") or []:
        bbox = item.get("bbox")
        if not bbox:
            continue
        expected.append({
            "class": item.get("class"),
            "rect": tuple(float(v) for v in bbox),
        })
    return match_boxes(predicted, expected)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", default="controlled_b3d_page")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = [
        item for item in manifest["items"]
        if item["kind"] == args.kind
    ][: args.limit or None]
    if args.kind == "all":
        items = manifest["items"][: args.limit or None]
    import torch
    from PIL import Image
    from transformers import (
        AutoModelForZeroShotObjectDetection,
        AutoProcessor,
    )
    from ultralytics import SAM

    started = time.perf_counter()
    processor = AutoProcessor.from_pretrained(
        "IDEA-Research/grounding-dino-tiny"
    )
    model = AutoModelForZeroShotObjectDetection.from_pretrained(
        "IDEA-Research/grounding-dino-tiny"
    ).eval()
    sam = SAM("sam2_t.pt")
    cold_start = round(time.perf_counter() - started, 2)
    report_rows = []
    for item in items:
        image_path = ROOT / item["image"]
        image = Image.open(image_path).convert("RGB")
        for prompt_name, prompt in PROMPTS.items():
            inputs = processor(
                images=image, text=prompt, return_tensors="pt"
            )
            t0 = time.perf_counter()
            with torch.no_grad():
                outputs = model(**inputs)
            inference = time.perf_counter() - t0
            result = processor.post_process_grounded_object_detection(
                outputs,
                inputs.input_ids,
                threshold=0.10,
                text_threshold=0.10,
                target_sizes=[image.size[::-1]],
            )[0]
            raw = []
            for box, score, label in zip(
                result["boxes"], result["scores"], result["text_labels"]
            ):
                raw.append({
                    "label": str(label),
                    "score": round(float(score), 4),
                    "box": [round(float(value), 2) for value in box],
                })
            for threshold in (0.15, 0.25, 0.35):
                predicted = []
                for row in raw:
                    if row["score"] < threshold:
                        continue
                    cls = _class_for(row["label"])
                    if cls is None:
                        continue
                    x1, y1, x2, y2 = row["box"]
                    predicted.append({
                        "class": cls,
                        "rect": (x1, y1, x2 - x1, y2 - y1),
                    })
                metrics = _score(predicted, item["labels"])
                report_rows.append({
                    "item_id": item["id"],
                    "kind": item["kind"],
                    "prompt": prompt_name,
                    "threshold": threshold,
                    "seconds": round(inference, 3),
                    "objects": len(predicted),
                    "metrics": metrics,
                    "raw": raw if threshold == 0.25 else None,
                })
            # SAM2 проверяет маски для боксов при пороге 0.25.
            boxes = [
                row["box"] for row in raw if row["score"] >= 0.25
            ]
            masks = 0
            sam_seconds = 0.0
            if prompt_name == "base" and boxes:
                t1 = time.perf_counter()
                try:
                    sam_result = sam(
                        str(image_path), bboxes=boxes, verbose=False
                    )[0]
                    masks = (
                        len(sam_result.masks.data)
                        if sam_result.masks is not None else 0
                    )
                except Exception:  # noqa: BLE001
                    masks = 0
                sam_seconds = round(time.perf_counter() - t1, 3)
            for row in report_rows[-3:]:
                row["sam_masks"] = masks
                row["sam_seconds"] = sam_seconds
        print(item["id"], "done", flush=True)
    out = OUT_DIR / f"CV_{args.kind}.json"
    out.write_text(
        json.dumps({
            "kind": args.kind,
            "items": len(items),
            "cold_start_s": cold_start,
            "rows": report_rows,
            "note": "CPU; пороги применяются к одним и тем же детекциям.",
        }, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps({
        "items": len(items),
        "cold_start_s": cold_start,
        "out": str(out),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
