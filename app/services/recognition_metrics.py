"""Метрики распознавания: bbox IoU, precision/recall/F1, размеры, counts."""

from __future__ import annotations

from typing import Any

OBJECT_CLASSES = (
    "module", "door", "drawer", "shelf", "niche",
    "equipment", "decor",
)


def _rect(bbox: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    try:
        x, y, w, h = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return None
    return (x, y, w, h)


def bbox_pct_to_pixels(
    bbox: Any, width: int, height: int
) -> tuple[float, float, float, float] | None:
    rect = _rect(bbox)
    if rect is None:
        return None
    x, y, w, h = rect
    # Допускаем три формата: проценты, доли 0..1, пиксели.
    values = (x, y, w, h)
    if max(values) <= 1.5 and max(width, height) > 2:
        return (x * width, y * height, w * width, h * height)
    if max(values) <= 100.5 and max(width, height) > 100:
        return (x * width / 100, y * height / 100, w * width / 100, h * height / 100)
    if max(values) <= 1000.5 and max(width, height) > 1000:
        return (
            x * width / 1000,
            y * height / 1000,
            w * width / 1000,
            h * height / 1000,
        )
    return rect


def iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ax1, ay1, ax2, ay2 = ax, ay, ax + aw, ay + ah
    bx1, by1, bx2, by2 = bx, by, bx + bw, by + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, aw) * max(0.0, ah)
    area_b = max(0.0, bw) * max(0.0, bh)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _predicted_objects(
    result: dict[str, Any], width: int, height: int
) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []

    def add(cls: str, raw: Any, **extra: Any) -> None:
        rect = bbox_pct_to_pixels(raw, width, height)
        if rect is not None:
            objects.append({"class": cls, "rect": rect, **extra})

    for module in result.get("modules") or []:
        if not isinstance(module, dict):
            continue
        add("module", module.get("bbox_pct"))
        for door in module.get("doors") or []:
            if isinstance(door, dict):
                add("door", door.get("bbox_pct"))
        for drawer in module.get("drawers") or []:
            if isinstance(drawer, dict):
                add("drawer", drawer.get("bbox_pct"))
        for shelf in module.get("shelves") or []:
            if isinstance(shelf, dict):
                add("shelf", shelf.get("bbox_pct"))
        for niche in module.get("niches") or []:
            if isinstance(niche, dict):
                add("niche", niche.get("bbox_pct"))
        for item in module.get("equipment") or []:
            if isinstance(item, dict):
                add("equipment", item.get("bbox_pct"))
    for item in result.get("equipment") or []:
        if isinstance(item, dict):
            add("equipment", item.get("bbox_pct"))
    for item in result.get("decor") or []:
        if isinstance(item, dict):
            add("decor", item.get("bbox_pct"))
    return objects


def _ground_truth_objects(
    labels: dict[str, Any], width: int, height: int
) -> list[dict[str, Any]]:
    result = []
    for item in labels.get("objects") or []:
        bbox = item.get("bbox")
        rect = _rect(bbox)
        if rect is None:
            continue
        result.append({
            "class": str(item.get("class") or ""),
            "rect": rect,
        })
    return result


def match_boxes(
    predicted: list[dict[str, Any]],
    expected: list[dict[str, Any]],
    classes: tuple[str, ...] = OBJECT_CLASSES,
    threshold: float = 0.5,
) -> dict[str, Any]:
    stats = {}
    false_objects = 0
    total_tp = total_fp = total_fn = 0
    for cls in classes:
        pred = [item for item in predicted if item["class"] == cls]
        gt = [item for item in expected if item["class"] == cls]
        used: set[int] = set()
        tp = 0
        fp = 0
        for item in pred:
            best_index = None
            best_iou = 0.0
            for index, target in enumerate(gt):
                if index in used:
                    continue
                score = iou(item["rect"], target["rect"])
                if score > best_iou:
                    best_iou = score
                    best_index = index
            if best_index is not None and best_iou >= threshold:
                used.add(best_index)
                tp += 1
            else:
                fp += 1
        fn = len(gt) - len(used)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )
        stats[cls] = {
            "tp": tp, "fp": fp, "fn": fn,
            "gt_count": len(gt),
            "pred_count": len(pred),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }
        false_objects += fp
        total_tp += tp
        total_fp += fp
        total_fn += fn
    precision = total_tp / (total_tp + total_fp) if total_tp + total_fp else 0.0
    recall = total_tp / (total_tp + total_fn) if total_tp + total_fn else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0.0
    )
    return {
        "classes": stats,
        "micro": {
            "tp": total_tp, "fp": total_fp, "fn": total_fn,
            "gt_count": total_tp + total_fn,
            "pred_count": total_tp + total_fp,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        },
        "macro_f1": round(
            sum(row["f1"] for row in stats.values()) / len(stats), 4
        ) if stats else 0.0,
        "false_objects": false_objects,
    }


def _count(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) else 0


def predicted_counts(result: dict[str, Any]) -> dict[str, int]:
    modules = [
        module for module in result.get("modules") or []
        if isinstance(module, dict)
    ]
    doors = 0
    drawers = 0
    shelves = 0
    niches = 0
    for module in modules:
        doors += sum(
            max(1, _count(item.get("count") or 1))
            for item in module.get("doors") or []
            if isinstance(item, dict)
        )
        drawers += sum(
            max(1, _count(item.get("count") or 1))
            for item in module.get("drawers") or []
            if isinstance(item, dict)
        )
        shelves += len(module.get("shelves") or [])
        niches += len(module.get("niches") or [])
    return {
        "modules": len(modules),
        "doors": doors,
        "drawers": drawers,
        "shelves": shelves,
        "niches": niches,
        "equipment": len(result.get("equipment") or []) + sum(
            len(module.get("equipment") or []) for module in modules
        ),
        "decor": len(result.get("decor") or []),
    }


def score_page(
    prediction: dict[str, Any],
    labels: dict[str, Any],
    *,
    image_width: int,
    image_height: int,
    measured_objects: bool = True,
) -> dict[str, Any]:
    pred_objects = _predicted_objects(
        prediction, image_width, image_height
    )
    gt_objects = _ground_truth_objects(
        labels, image_width, image_height
    )
    object_metrics = (
        match_boxes(pred_objects, gt_objects) if measured_objects
        and gt_objects else None
    )
    counts = predicted_counts(prediction)
    errors = {}
    count_checks = {}
    for field in ("modules", "doors", "drawers", "shelves", "niches"):
        expected = labels.get(field)
        if expected is None:
            continue
        got = counts[field]
        errors[field] = abs(got - int(expected))
        count_checks[field] = got == int(expected)
    width_truth = labels.get("width_mm")
    width_pred = prediction.get("total_width_mm")
    width_relative = None
    if (
        isinstance(width_truth, (int, float)) and width_truth > 0
        and isinstance(width_pred, (int, float)) and width_pred > 0
    ):
        width_relative = abs(float(width_pred) - float(width_truth)) / float(width_truth)
    truth_materials = labels.get("materials")
    pred_materials = prediction.get("materials") or []
    material_f1 = None
    if isinstance(truth_materials, list):
        truth_set = {str(value).casefold() for value in truth_materials}
        pred_set = {str(value).casefold() for value in pred_materials}
        if truth_set or pred_set:
            precision = (
                len(truth_set & pred_set) / len(pred_set) if pred_set else 0.0
            )
            recall = (
                len(truth_set & pred_set) / len(truth_set) if truth_set else 0.0
            )
            material_f1 = (
                2 * precision * recall / (precision + recall)
                if precision + recall else 0.0
            )
    return {
        "objects": object_metrics,
        "predicted_counts": counts,
        "count_errors": errors,
        "count_exact": count_checks,
        "width_relative_error": (
            round(width_relative, 5) if width_relative is not None else None
        ),
        "material_f1": (
            round(material_f1, 4) if material_f1 is not None else None
        ),
    }


def aggregate_scores(scores: list[dict[str, Any]]) -> dict[str, Any]:
    classes = OBJECT_CLASSES
    totals = {
        cls: {"tp": 0, "fp": 0, "fn": 0} for cls in classes
    }
    object_pages = 0
    false_objects = 0
    for score in scores:
        metrics = score.get("objects")
        if not metrics:
            continue
        object_pages += 1
        false_objects += metrics["false_objects"]
        for cls in classes:
            row = metrics["classes"][cls]
            totals[cls]["tp"] += row["tp"]
            totals[cls]["fp"] += row["fp"]
            totals[cls]["fn"] += row["fn"]
    class_rows = {}
    for cls, row in totals.items():
        precision = row["tp"] / (row["tp"] + row["fp"]) if row["tp"] + row["fp"] else 0.0
        recall = row["tp"] / (row["tp"] + row["fn"]) if row["tp"] + row["fn"] else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )
        class_rows[cls] = {
            **row,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }
    macro_f1 = (
        round(
            sum(row["f1"] for row in class_rows.values()) / len(classes),
            4,
        )
        if object_pages else None
    )
    count_fields = ("modules", "doors", "drawers", "shelves", "niches")
    count_stats = {}
    for field in count_fields:
        errors = [
            score["count_errors"][field]
            for score in scores if field in score.get("count_errors", {})
        ]
        exact = [
            score["count_exact"][field]
            for score in scores if field in score.get("count_exact", {})
        ]
        if errors:
            count_stats[field] = {
                "measured": len(errors),
                "exact": sum(exact),
                "exact_rate": round(sum(exact) / len(exact), 4),
                "mae": round(sum(errors) / len(errors), 4),
            }
    width_errors = [
        score["width_relative_error"]
        for score in scores
        if score.get("width_relative_error") is not None
    ]
    material_scores = [
        score["material_f1"] for score in scores
        if score.get("material_f1") is not None
    ]
    return {
        "objects": {
            "pages": object_pages,
            "classes": class_rows,
            "macro_f1": macro_f1,
            "false_objects": false_objects,
        },
        "counts": count_stats,
        "width": {
            "measured": len(width_errors),
            "mae_relative": round(
                sum(width_errors) / len(width_errors), 5
            ) if width_errors else None,
            "max_relative": round(max(width_errors), 5)
            if width_errors else None,
        },
        "materials": {
            "measured": len(material_scores),
            "mean_f1": round(
                sum(material_scores) / len(material_scores), 4
            ) if material_scores else None,
        },
    }


__all__ = [
    "OBJECT_CLASSES",
    "aggregate_scores",
    "bbox_pct_to_pixels",
    "iou",
    "match_boxes",
    "predicted_counts",
    "score_page",
]
