"""Оценка объектного F1 по bbox-разметке Web (train/val)."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image

from app.services.recognition_annotation import (
    load_annotation,
    load_tasks,
)
from app.services.recognition_hybrid import refine_prediction
from app.services.recognition_metrics import (
    _predicted_objects,
    match_boxes,
)

RESP = (
    ROOT / "docs/bazis/recognition/model_benchmark/responses"
    / "first2/openai_gpt-6-luna"
)
OUT = (
    ROOT / "docs/bazis/recognition/annotations"
    / "REAL_BBOX_EVAL_2026-12-16.json"
)
OUT_VIEW = (
    ROOT / "docs/bazis/recognition/annotations"
    / "REAL_BBOX_EVAL_VIEW_2026-12-16.json"
)
CLASSES = ("module", "door", "drawer")


def _inside(rect: list[float], scope: list[float]) -> bool:
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    return (
        scope[0] <= cx <= scope[0] + scope[2]
        and scope[1] <= cy <= scope[1] + scope[3]
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--view", action="store_true")
    args = parser.parse_args()
    totals = {
        key: {"tp": 0, "fp": 0, "fn": 0, "pages": 0, "gt": 0}
        for key in CLASSES
    }
    test_totals = {
        key: {"tp": 0, "fp": 0, "fn": 0, "pages": 0, "gt": 0}
        for key in CLASSES
    }
    pages = []
    for task in load_tasks():
        annotation = load_annotation(task["id"])
        if annotation is None:
            continue
        response_path = RESP / f"{task['id']}.json"
        if not response_path.is_file():
            response_path = (
                ROOT / "docs/bazis/recognition/model_benchmark/responses"
                / "test/openai_gpt-6-luna" / f"{task['id']}.json"
            )
        if args.view:
            response_path = (
                ROOT / "docs/bazis/recognition/model_benchmark/responses"
                / "test_view/openai_gpt-6-luna" / f"{task['id']}.json"
            )
            if not response_path.is_file():
                continue
        if not response_path.is_file():
            continue
        record = json.loads(response_path.read_text(encoding="utf-8"))
        prediction = record.get("prediction") or record.get("result")
        if not record.get("ok", bool(prediction)) or not prediction:
            continue
        with Image.open(ROOT / str(task["image"]).replace("\\", "/")) as image:
            width, height = image.size
        prediction = refine_prediction(
            prediction, ROOT / str(task["image"]).replace("\\", "/")
        )
        predicted = _predicted_objects(prediction, width, height)
        scope = task.get("scope_bbox_px")
        if scope:
            predicted = [
                item for item in predicted
                if _inside(item["rect"], scope)
            ]
        predicted = [
            item for item in predicted
            if item["class"] in CLASSES
        ]
        expected = [
            {"class": item["class"], "rect": item["bbox"]}
            for item in annotation.get("labels") or []
            if item.get("class") in CLASSES
        ]
        result = match_boxes(
            predicted, expected, classes=CLASSES
        )
        page_row = {
            "id": task["id"],
            "split": task.get("split"),
            "classes": {},
        }
        for key in CLASSES:
            stats = result["classes"][key]
            page_row["classes"][key] = {
                "f1": stats["f1"],
                "tp": stats["tp"], "fp": stats["fp"], "fn": stats["fn"],
            }
            totals[key]["tp"] += stats["tp"]
            totals[key]["fp"] += stats["fp"]
            totals[key]["fn"] += stats["fn"]
            totals[key]["gt"] += stats["tp"] + stats["fn"]
            if stats["tp"] + stats["fn"] > 0:
                totals[key]["pages"] += 1
            if task.get("split") == "test":
                test_totals[key]["tp"] += stats["tp"]
                test_totals[key]["fp"] += stats["fp"]
                test_totals[key]["fn"] += stats["fn"]
                test_totals[key]["gt"] += stats["tp"] + stats["fn"]
                if stats["tp"] + stats["fn"] > 0:
                    test_totals[key]["pages"] += 1
        pages.append(page_row)

    def build_report(bucket: dict[str, dict[str, int]]) -> dict[str, Any]:
        class_report = {}
        for key, stats in bucket.items():
            tp, fp, fn = stats["tp"], stats["fp"], stats["fn"]
            precision = tp / (tp + fp) if tp + fp else None
            recall = tp / (tp + fn) if tp + fn else None
            if tp + fp + fn == 0:
                f1 = None
            elif precision is not None and recall is not None and precision + recall:
                f1 = 2 * precision * recall / (precision + recall)
            else:
                f1 = 0.0
            class_report[key] = {
                **stats,
                "precision": round(precision, 4) if precision is not None else None,
                "recall": round(recall, 4) if recall is not None else None,
                "f1": round(f1, 4) if f1 is not None else None,
            }
        values = [
            row["f1"] for row in class_report.values()
            if row["f1"] is not None
        ]
        return {
            "classes": class_report,
            "macro_f1": round(sum(values) / len(values), 4) if values else None,
        }

    class_report = build_report(totals)
    test_report = build_report(test_totals)
    report = {
        "note": (
            "Объектный F1 по bbox-разметке Web, включая независимые "
            "test-листы 0009 (нижняя фронтальная проекция) и 0012 "
            "(верхняя фронтальная проекция). Это не подмена счётного "
            "F1; классы ограничены module/door/drawer."
        ),
        "pages": pages,
        "classes": class_report,
        "macro_f1": build_report(totals)["macro_f1"],
        "independent_test": test_report,
    }
    target = OUT_VIEW if args.view else OUT
    report["mode"] = "view_crop" if args.view else "full_page"
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps({
        "classes": report["classes"],
        "independent_test": report["independent_test"],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
