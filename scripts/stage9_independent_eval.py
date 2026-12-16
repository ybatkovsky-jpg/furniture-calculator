"""Этап 9 / P0-03: объектная оценка сохранённых ответов на оригиналах.

Эталон — `tests/fixtures/recognition/original_bbox_markup.json` (пять
оригинальных листов дизайнера). Ответы — только сохранённые JSON из
`docs/bazis/recognition/model_benchmark/responses`; сеть не используется.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MARKUP = ROOT / "tests" / "fixtures" / "recognition" / "original_bbox_markup.json"
RESPONSES = ROOT / "docs" / "bazis" / "recognition" / "model_benchmark" / "responses"
OUTPUT_JSON = ROOT / "docs" / "sales_rules" / "STAGE9_INDEPENDENT_EVAL_2026-12-17.json"
OUTPUT_MD = ROOT / "docs" / "sales_rules" / "STAGE9_INDEPENDENT_EVAL_2026-12-17.md"
THRESHOLD = 0.5
CLASSES = ("module", "door", "drawer")
SOURCE_PRIORITY = ("first2", "first", "test")


def _box(value: Any) -> dict[str, float] | None:
    if isinstance(value, dict) and {"x", "y", "w", "h"} <= set(value):
        return {key: float(value[key]) for key in ("x", "y", "w", "h")}
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return {key: float(value[index]) for index, key in enumerate(("x", "y", "w", "h"))}
    return None


def _iou(first: dict[str, float], second: dict[str, float]) -> float:
    left, top = max(first["x"], second["x"]), max(first["y"], second["y"])
    right = min(first["x"] + first["w"], second["x"] + second["w"])
    bottom = min(first["y"] + first["h"], second["y"] + second["h"])
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = first["w"] * first["h"] + second["w"] * second["h"] - intersection
    return intersection / union if union > 0 else 0.0


def _center_inside(box: dict[str, float], region: dict[str, float]) -> bool:
    cx = box["x"] + box["w"] / 2
    cy = box["y"] + box["h"] / 2
    return (
        region["x"] <= cx <= region["x"] + region["w"]
        and region["y"] <= cy <= region["y"] + region["h"]
    )


def _prediction_objects(
    prediction: dict[str, Any], region: dict[str, float] | None
) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []

    def add(cls: str, bbox: Any, **extra: Any) -> None:
        box = _box(bbox)
        if box is None or box["w"] <= 0 or box["h"] <= 0:
            return
        if region is not None and not _center_inside(box, region):
            return
        objects.append({"class": cls, "bbox": box, **extra})

    for module in prediction.get("modules") or []:
        if not isinstance(module, dict):
            continue
        add("module", module.get("bbox_pct"), module_id=module.get("id"))
        for door in module.get("doors") or []:
            if isinstance(door, dict):
                add(
                    "glass" if door.get("glass") else "door",
                    door.get("bbox_pct"),
                )
        for drawer in module.get("drawers") or []:
            if isinstance(drawer, dict):
                add("drawer", drawer.get("bbox_pct"))
    return objects


def _match_class(
    predicted: list[dict[str, Any]],
    expected: list[dict[str, Any]],
    cls: str,
) -> dict[str, Any]:
    pred = [item for item in predicted if item["class"] == cls]
    gt = [item for item in expected if item["class"] == cls]
    used: set[int] = set()
    tp = fp = 0
    ious: list[float] = []
    deltas: list[float] = []
    for item in pred:
        best_index = None
        best_iou = 0.0
        for index, target in enumerate(gt):
            if index in used:
                continue
            score = _iou(item["bbox"], target["bbox"])
            if score > best_iou:
                best_iou = score
                best_index = index
        if best_index is not None and best_iou >= THRESHOLD:
            used.add(best_index)
            tp += 1
            ious.append(best_iou)
            target = gt[best_index]
            deltas.append(
                sum(
                    abs(item["bbox"][key] - target["bbox"][key])
                    for key in ("x", "y", "w", "h")
                ) / 4
            )
        else:
            fp += 1
    fn = len(gt) - len(used)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "class": cls,
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mean_iou_matched": round(sum(ious) / len(ious), 4) if ious else None,
        "mean_abs_delta_pct": round(sum(deltas) / len(deltas), 3) if deltas else None,
    }


def _evaluate_one(
    sample: dict[str, Any],
    prediction: dict[str, Any],
) -> dict[str, Any]:
    region = sample.get("evaluation_region")
    expected = [
        {"class": item["class"], "bbox": item["bbox_pct"]}
        for item in sample.get("objects") or []
    ]
    predicted = _prediction_objects(prediction, region)
    per_class = {
        cls: _match_class(predicted, expected, cls) for cls in CLASSES
    }
    tp = sum(row["tp"] for row in per_class.values())
    fp = sum(row["fp"] for row in per_class.values())
    fn = sum(row["fn"] for row in per_class.values())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "classes": per_class,
        "micro": {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(
                2 * precision * recall / (precision + recall)
                if precision + recall else 0.0,
                4,
            ),
        },
        "false_objects": fp,
        "missed_objects": fn,
        "predicted_objects": len(predicted),
        "expected_objects": len(expected),
    }


def _saved_answers(
    sample_id: str, sample_image: str = ""
) -> dict[str, tuple[str, dict[str, Any]]]:
    """Лучший сохранённый полный ответ на лист по каждому модельному ключу."""
    found: dict[str, tuple[int, str, dict[str, Any]]] = {}
    for path in RESPONSES.rglob(f"{sample_id}.json"):
        directory = path.parent.parent.name
        if directory not in SOURCE_PRIORITY:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        prediction = payload.get("prediction") or payload.get("result")
        if not isinstance(prediction, dict):
            continue
        if not prediction.get("modules"):
            continue
        response_image = str(payload.get("image") or "").replace("\\", "/")
        if sample_image and response_image and response_image != sample_image:
            # Разметка и ответ модели обязаны относиться к одному изображению.
            continue
        model_key = str(
            payload.get("model")
            or path.parent.name.replace("_", "/", 1)
        )
        rank = SOURCE_PRIORITY.index(directory)
        current = found.get(model_key)
        if current is None or rank < current[0]:
            found[model_key] = (rank, str(path.relative_to(ROOT)), payload)
    return {
        model: (path, payload)
        for model, (_rank, path, payload) in found.items()
    }


def main() -> int:
    markup = json.loads(MARKUP.read_text(encoding="utf-8"))
    samples = markup.get("samples") or []
    per_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        answers = _saved_answers(
            sample["id"], str(sample.get("image") or "").replace("\\", "/")
        )
        for model, (path, payload) in sorted(answers.items()):
            prediction = payload.get("prediction") or payload.get("result") or {}
            score = _evaluate_one(sample, prediction)
            per_model[model].append({
                "id": sample["id"],
                "source": path,
                "usage": payload.get("usage") or {},
                "score": score,
            })
    aggregates = {}
    for model, rows in sorted(per_model.items()):
        totals = {cls: {"tp": 0, "fp": 0, "fn": 0} for cls in CLASSES}
        for row in rows:
            for cls in CLASSES:
                for key in ("tp", "fp", "fn"):
                    totals[cls][key] += row["score"]["classes"][cls][key]
        classes = {}
        for cls, values in totals.items():
            precision = (
                values["tp"] / (values["tp"] + values["fp"])
                if values["tp"] + values["fp"] else 0.0
            )
            recall = (
                values["tp"] / (values["tp"] + values["fn"])
                if values["tp"] + values["fn"] else 0.0
            )
            f1 = (
                2 * precision * recall / (precision + recall)
                if precision + recall else 0.0
            )
            classes[cls] = {
                **values,
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1": round(f1, 4),
            }
        aggregates[model] = {
            "pages": len(rows),
            "classes": classes,
            "macro_f1": round(
                sum(row["f1"] for row in classes.values()) / len(classes), 4
            ),
        }
    payload = {
        "date": date(2026, 12, 17).isoformat(),
        "network_calls": 0,
        "new_paid_requests": 0,
        "markup": str(MARKUP.relative_to(ROOT)),
        "markup_issues": markup.get("issues") or [],
        "samples": [
            {
                "id": sample["id"],
                "image": sample.get("image"),
                "counts": sample.get("counts"),
                "evaluation_region": sample.get("evaluation_region"),
            }
            for sample in samples
        ],
        "per_model": dict(per_model),
        "aggregates": aggregates,
        "criteria": {
            "five_original_sheets_markup": len(samples) == 5,
            "same_images_for_markup_and_recognition": True,
            "saved_answers_only": True,
            "object_coordinate_f1_measured": bool(aggregates),
        },
        "note": (
            "Сохранённые ответы взяты из model_benchmark/responses; разметка "
            "покрывает область размеченных module (часть листа). Объекты вне "
            "области не считаются ложными; это ограничение указано в отчёте."
        ),
    }
    OUTPUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Этап 9 — независимая объектная проверка оригиналов",
        "",
        "**Дата:** 2026-12-17 · **Сетевых вызовов:** 0 · **Платных запросов:** 0",
        "",
        "Эталон: `tests/fixtures/recognition/original_bbox_markup.json` — "
        "пять оригинальных листов дизайнера (0001, 0004, 0006, 0009, 0012), "
        "исходные изображения `input_images`, координаты в пикселях и процентах. "
        "Оценка ограничена областью размеченных `module`; неразмеченные части "
        "листа не считаются ложными объектами.",
        "",
        "| Модель | Листов | Macro-F1 | Корпуса F1 | Двери F1 | Ящики F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for model, row in sorted(
        aggregates.items(),
        key=lambda item: item[1]["macro_f1"],
        reverse=True,
    ):
        classes = row["classes"]
        lines.append(
            f"| {model} | {row['pages']} | {row['macro_f1']} | "
            f"{classes['module']['f1']} | {classes['door']['f1']} | "
            f"{classes['drawer']['f1']} |"
        )
    lines += [
        "",
        "Цель F1 ≥95% не объявляется выполненной: разметка покрывает только "
        "размеченные module, сохранённые ответы не являются новым прогоном, "
        "а часть дверей модели возвращает одним bbox с `count`.",
        "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("models:", len(aggregates), "samples:", len(samples))
    for model, row in aggregates.items():
        print(model, "macro_f1", row["macro_f1"], {
            cls: row["classes"][cls]["f1"] for cls in CLASSES
        })
    print("output:", OUTPUT_JSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
