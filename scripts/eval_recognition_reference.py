"""REC-02: оценка распознавания на независимом эталонном наборе.

Набор: `tests/fixtures/recognition_reference/manifest.json`.
Эталоны — только owner brief и выгрузки ПРО100; ответы модели/кэш не
используются. Изображения альбома лежат локально в
`data/recognition_reference/images/` (в Git не коммитятся: ПДн).

Пример:
    python scripts/eval_recognition_reference.py \
        --predictions predictions.json --check-images
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

DEFAULT_MANIFEST = (
    Path("tests") / "fixtures" / "recognition_reference" / "manifest.json"
)
DEFAULT_IMAGES = Path("data") / "recognition_reference" / "images"


def load_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_manifest(manifest: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    items = manifest.get("items") or []
    ids = [str(item.get("id") or "") for item in items]
    if len(ids) != len(set(ids)):
        problems.append("duplicate item ids")
    for item in items:
        item_id = str(item.get("id") or "")
        if not item_id:
            problems.append("item without id")
            continue
        status = item.get("label_status")
        if status not in {"confirmed", "pending"}:
            problems.append(f"{item_id}: bad label_status")
        if status == "confirmed" and not item.get("labels"):
            problems.append(f"{item_id}: confirmed without labels")
        if item.get("kind") == "album_page":
            digest = str(item.get("sha256") or "")
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                problems.append(f"{item_id}: bad sha256")
            if not item.get("image"):
                problems.append(f"{item_id}: no image path")
    return problems


def check_images(
    manifest: dict[str, Any], images_dir: Path = DEFAULT_IMAGES
) -> list[str]:
    problems: list[str] = []
    for item in manifest.get("items") or []:
        if item.get("kind") != "album_page":
            continue
        path = images_dir / Path(str(item["image"])).name
        if not path.exists():
            problems.append(f"{item['id']}: image missing")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item.get("sha256"):
            problems.append(f"{item['id']}: sha256 mismatch")
    return problems


def iou(box_a: list[float], box_b: list[float]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    inter_w = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    inter_h = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = inter_w * inter_h
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union else 0.0


def _match_modules(
    predicted: list[dict[str, Any]], expected: list[dict[str, Any]], threshold: float = 0.5
) -> tuple[int, int, int, list[float]]:
    """Жадное сопоставление bbox по IoU; возвращает TP/FP/FN и IoU."""
    used: set[int] = set()
    tp = 0
    ious: list[float] = []
    for pred in predicted:
        best_index = -1
        best_iou = 0.0
        for index, ref in enumerate(expected):
            if index in used:
                continue
            score = iou(pred.get("bbox") or [0, 0, 0, 0], ref.get("bbox") or [0, 0, 0, 0])
            if score > best_iou:
                best_iou, best_index = score, index
        if best_index >= 0 and best_iou >= threshold:
            used.add(best_index)
            tp += 1
            ious.append(best_iou)
    return tp, len(predicted) - tp, len(expected) - tp, ious


def evaluate(
    manifest: dict[str, Any], predictions: dict[str, Any]
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    width_errors: list[float] = []
    facade_errors: list[int] = []
    panel_errors: list[int] = []
    tp = fp = fn = 0
    matched_ious: list[float] = []
    missing: list[str] = []

    for item in manifest.get("items") or []:
        if item.get("label_status") != "confirmed":
            continue
        item_id = item["id"]
        pred = predictions.get(item_id)
        if pred is None:
            missing.append(item_id)
            continue
        labels = item["labels"]
        row: dict[str, Any] = {"id": item_id, "kind": item["kind"]}
        if item["kind"] == "album_page":
            expected_width = float(labels["total_width_mm"])
            width_error = abs(float(pred["total_width_mm"]) - expected_width) / expected_width
            facade_error = abs(int(pred["facades"]) - int(labels["facades"]))
            width_errors.append(width_error)
            facade_errors.append(facade_error)
            row.update(
                width_error=round(width_error, 4),
                facade_error=facade_error,
                facade_exact=facade_error == 0,
            )
            expected_modules = labels.get("modules") or []
            predicted_modules = pred.get("modules") or []
            if expected_modules or predicted_modules:
                i_tp, i_fp, i_fn, ious = _match_modules(predicted_modules, expected_modules)
                tp += i_tp
                fp += i_fp
                fn += i_fn
                matched_ious.extend(ious)
                row.update(module_tp=i_tp, module_fp=i_fp, module_fn=i_fn)
        else:
            panel_error = abs(int(pred["panels_count"]) - int(labels["panels_count"]))
            panel_errors.append(panel_error)
            row["panel_error"] = panel_error
        rows.append(row)

    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    return {
        "items_total": len(manifest.get("items") or []),
        "items_confirmed": sum(
            1 for item in manifest.get("items") or []
            if item.get("label_status") == "confirmed"
        ),
        "items_evaluated": len(rows),
        "missing_predictions": missing,
        "width_mae": round(sum(width_errors) / len(width_errors), 4) if width_errors else None,
        "width_max": round(max(width_errors), 4) if width_errors else None,
        "facade_mae": round(sum(facade_errors) / len(facade_errors), 3) if facade_errors else None,
        "facade_exact_rate": (
            round(sum(1 for error in facade_errors if error == 0) / len(facade_errors), 4)
            if facade_errors else None
        ),
        "panel_mae": round(sum(panel_errors) / len(panel_errors), 3) if panel_errors else None,
        "module_precision": round(precision, 4) if precision is not None else None,
        "module_recall": round(recall, 4) if recall is not None else None,
        "module_f1": round(f1, 4) if f1 is not None else None,
        "module_mean_iou": (
            round(sum(matched_ious) / len(matched_ious), 4) if matched_ious else None
        ),
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--predictions", type=Path)
    parser.add_argument("--check-images", action="store_true")
    args = parser.parse_args(argv)
    manifest = load_manifest(args.manifest)
    problems = validate_manifest(manifest)
    if args.check_images:
        problems.extend(check_images(manifest))
    if problems:
        print("ОШИБКИ:", *problems, sep="\n- ")
        return 1
    if not args.predictions:
        print(
            f"manifest ok: {len(manifest['items'])} items, "
            f"{sum(1 for i in manifest['items'] if i['label_status'] == 'confirmed')} confirmed"
        )
        return 0
    predictions = json.loads(args.predictions.read_text(encoding="utf-8"))
    report = evaluate(manifest, predictions)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
