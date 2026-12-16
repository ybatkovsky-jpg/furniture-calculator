"""Этап 8: независимая проверка разметки и сохранённых ответов моделей.

Скрипт не обращается к сети и не вызывает vision-модель. Он:
* восстанавливает эталонную разметку пяти листов из B3D-геометрии и
  сверяет её с зафиксированной фикстурой;
* оценивает сохранённые ответы моделей на пяти листах (там, где они есть);
* отдельно проверяет пять оригинальных листов альбома (не SVG из B3D) по
  сохранённым `raw_observation`.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_replay import reprocess_observation

VALIDATION = ROOT / "tests" / "fixtures" / "recognition" / "validation_sample.json"
SAVED_EXAMPLES = ROOT / "tests" / "fixtures" / "recognition" / "saved_examples.json"
REAL_PROJECTS = ROOT / "data" / "real_projects"
INPUT_IMAGES = ROOT / "input_images"
OUTPUT_JSON = ROOT / "docs" / "sales_rules" / "STAGE8_INDEPENDENT_EVAL_2026-12-17.json"
OUTPUT_MD = ROOT / "docs" / "sales_rules" / "STAGE8_INDEPENDENT_EVAL_2026-12-17.md"
THRESHOLD = 0.5


def _box(value: Any) -> dict[str, float] | None:
    if isinstance(value, dict) and {"x", "y", "w", "h"} <= set(value):
        return {key: float(value[key]) for key in ("x", "y", "w", "h")}
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return {key: float(value[index]) for index, key in enumerate(("x", "y", "w", "h"))}
    return None


def _iou(first: dict[str, float], second: dict[str, float]) -> float:
    left = max(first["x"], second["x"])
    top = max(first["y"], second["y"])
    right = min(first["x"] + first["w"], second["x"] + second["w"])
    bottom = min(first["y"] + first["h"], second["y"] + second["h"])
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = (
        first["w"] * first["h"] + second["w"] * second["h"] - intersection
    )
    return intersection / union if union > 0 else 0.0


def _verify_reference() -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_recognition_validation_sample as builder

    fixture = json.loads(VALIDATION.read_text(encoding="utf-8"))
    rebuilt = {
        sample_id: builder._build_one(sample_id, folder)
        for sample_id, folder in builder.SAMPLES
    }
    rows = []
    all_ok = True
    for sample in fixture["samples"]:
        sample_id = sample["id"]
        expected = rebuilt[sample_id]
        issues: list[str] = []
        if sample.get("objects") != expected.get("objects"):
            issues.append("objects не совпадают с пересборкой из B3D")
        if sample.get("fronts") != expected.get("fronts"):
            issues.append("fronts не совпадают с пересборкой из B3D")
        objects = {item["id"]: item for item in sample.get("objects") or []}
        for item in [*sample.get("objects", []), *sample.get("fronts", [])]:
            box = _box(item.get("bbox_pct"))
            if box is None:
                issues.append(f"{item.get('id')}: нет bbox_pct")
                continue
            if box["w"] <= 0 or box["h"] <= 0:
                issues.append(f"{item.get('id')}: нулевой размер")
            if box["x"] < 0 or box["y"] < 0:
                issues.append(f"{item.get('id')}: отрицательная координата")
            if box["x"] + box["w"] > 100.5 or box["y"] + box["h"] > 100.5:
                issues.append(f"{item.get('id')}: выход за лист")
        front_ids = [item["id"] for item in sample.get("fronts") or []]
        if len(front_ids) != len(set(front_ids)):
            issues.append("повторяющиеся id фасадов")
        for front in sample.get("fronts") or []:
            parent = objects.get(front.get("module_id"))
            if parent is None:
                issues.append(f"{front.get('id')}: нет родительского корпуса")
                continue
            fb = _box(front.get("bbox_pct"))
            pb = _box(parent.get("bbox_pct"))
            if fb and pb and (
                fb["x"] < pb["x"] - 0.5
                or fb["y"] < pb["y"] - 0.5
                or fb["x"] + fb["w"] > pb["x"] + pb["w"] + 0.5
                or fb["y"] + fb["h"] > pb["y"] + pb["h"] + 0.5
            ):
                issues.append(f"{front.get('id')}: выходит за корпус")
        counts = Counter(item["kind"] for item in sample.get("fronts") or [])
        declared = sample.get("counts") or {}
        if declared.get("carcasses") != len(sample.get("objects") or []):
            issues.append("counts.carcasses не совпадает с objects")
        if declared.get("doors") != counts.get("door", 0):
            issues.append("counts.doors не совпадает с fronts")
        if declared.get("drawers") != counts.get("drawer", 0):
            issues.append("counts.drawers не совпадает с fronts")
        if declared.get("glass") != counts.get("glass", 0):
            issues.append("counts.glass не совпадает с fronts")
        all_ok = all_ok and not issues
        rows.append({
            "id": sample_id,
            "verified": not issues,
            "issues": issues,
            "objects": len(sample.get("objects") or []),
            "fronts": len(sample.get("fronts") or []),
            "counts": dict(counts),
        })
    return {"verified": all_ok, "samples": rows}


def _gt_boxes(sample: dict[str, Any]) -> list[dict[str, Any]]:
    boxes = [
        {"class": "module", "bbox": _box(item.get("bbox_pct")), "id": item.get("id")}
        for item in sample.get("objects") or []
    ]
    boxes += [
        {
            "class": str(item.get("kind")),
            "bbox": _box(item.get("bbox_pct")),
            "id": item.get("id"),
        }
        for item in sample.get("fronts") or []
    ]
    return [box for box in boxes if box["bbox"] is not None]


def _structured_boxes(result: dict[str, Any]) -> list[dict[str, Any]]:
    boxes: list[dict[str, Any]] = []
    for module in result.get("modules") or []:
        if not isinstance(module, dict):
            continue
        bbox = _box(module.get("bbox_pct"))
        if bbox:
            boxes.append({
                "class": "module", "bbox": bbox, "id": module.get("id"),
            })
        for door in module.get("doors") or []:
            if not isinstance(door, dict):
                continue
            door_box = _box(door.get("bbox_pct"))
            if door_box:
                boxes.append({
                    "class": "glass" if door.get("glass") else "door",
                    "bbox": door_box,
                    "id": None,
                })
        for drawer in module.get("drawers") or []:
            if not isinstance(drawer, dict):
                continue
            drawer_box = _box(drawer.get("bbox_pct"))
            if drawer_box:
                boxes.append({
                    "class": "drawer", "bbox": drawer_box, "id": None,
                })
    return boxes


def _match(
    predicted: list[dict[str, Any]],
    expected: list[dict[str, Any]],
    cls: str,
) -> dict[str, Any]:
    pred = [item for item in predicted if item["class"] == cls]
    gt = [item for item in expected if item["class"] == cls]
    used: set[int] = set()
    tp = fp = 0
    ious: list[float] = []
    deltas: list[list[float]] = []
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
            deltas.append([
                abs(item["bbox"][key] - target["bbox"][key])
                for key in ("x", "y", "w", "h")
            ])
        else:
            fp += 1
    fn = len(gt) - len(used)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    mean_delta = (
        sum(sum(row) / 4 for row in deltas) / len(deltas) if deltas else None
    )
    return {
        "class": cls,
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "coordinates": {
            "mean_iou": round(sum(ious) / len(ious), 4) if ious else None,
            "mean_abs_delta_pct": round(mean_delta, 3) if mean_delta is not None else None,
        },
    }


def _evaluate_prediction(
    sample: dict[str, Any],
    predicted: list[dict[str, Any]],
    *,
    source: str,
) -> dict[str, Any]:
    expected = _gt_boxes(sample)
    classes = ("module", "door", "glass", "drawer")
    per_class = {cls: _match(predicted, expected, cls) for cls in classes}
    tp = sum(row["tp"] for row in per_class.values())
    fp = sum(row["fp"] for row in per_class.values())
    fn = sum(row["fn"] for row in per_class.values())
    micro_f1 = (
        2 * tp / (2 * tp + fp + fn) if tp or fp or fn else 0.0
    )
    gt_counts = Counter(item["class"] for item in expected)
    pred_counts = Counter(item["class"] for item in predicted)
    return {
        "source": source,
        "classes": per_class,
        "micro_f1": round(micro_f1, 4),
        "false_objects": fp,
        "missed_objects": fn,
        "counts": {
            cls: {
                "predicted": pred_counts.get(cls, 0),
                "expected": gt_counts.get(cls, 0),
                "false": max(0, pred_counts.get(cls, 0) - gt_counts.get(cls, 0)),
                "missed": max(0, gt_counts.get(cls, 0) - pred_counts.get(cls, 0)),
            }
            for cls in classes
        },
    }


def _saved_structured_answers() -> dict[str, list[Path]]:
    answers: dict[str, list[Path]] = {}
    if not REAL_PROJECTS.is_dir():
        return answers
    for folder in sorted(REAL_PROJECTS.iterdir()):
        if folder.is_dir():
            files = sorted(folder.glob("RECOGNITION_*.json"))
            if files:
                answers[folder.name] = files
    return answers


def _evaluate_validation() -> dict[str, Any]:
    fixture = json.loads(VALIDATION.read_text(encoding="utf-8"))
    answers = _saved_structured_answers()
    samples = []
    for sample in fixture["samples"]:
        sample_id = sample["id"]
        has_answer = sample_id in answers
        samples.append({
            "id": sample_id,
            "labels": sample.get("counts"),
            "status": "no_saved_answer_for_this_svg_sheet",
            "saved_answers_for_other_images": (
                [path.name for path in answers[sample_id]]
                if has_answer else []
            ),
            "why_not_comparable": (
                "сохранённые ответы модели относятся к исходным изображениям "
                "проекта (data/real_projects), а не к SVG-листу, построенному "
                "из B3D; координаты этих изображений не совпадают"
                if has_answer else "сохранённого ответа модели для листа нет"
            ),
        })
    return {"samples": samples, "saved_answer_files": {
        key: [str(path.relative_to(ROOT)) for path in value]
        for key, value in answers.items()
    }}


def _evaluate_real_originals() -> dict[str, Any]:
    """Сохранённые ответы по исходным изображениям REAL-01…03 vs CONFIRMED."""
    rows = []
    for project in sorted(_saved_structured_answers()):
        folder = REAL_PROJECTS / project
        confirmed_path = folder / "CONFIRMED.json"
        summary_path = folder / "WEB_CONFIRM_SUMMARY.json"
        if not confirmed_path.is_file():
            continue
        confirmed = json.loads(confirmed_path.read_text(encoding="utf-8"))
        truth_modules = confirmed.get("modules") or []
        truth = {
            "modules": len(truth_modules),
            "doors": sum(
                int((module.get("facades") or {}).get("count") or 0)
                for module in truth_modules
            ),
            "drawers": sum(
                int((module.get("drawers") or {}).get("count") or 0)
                for module in truth_modules
            ),
        }
        for path in sorted(folder.glob("RECOGNITION_*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
            modules = result.get("modules") or []
            predicted = {
                "modules": len(modules),
                "doors": sum(
                    int(door.get("count") or 1)
                    for module in modules
                    for door in (module.get("doors") or [])
                    if isinstance(door, dict)
                ),
                "drawers": sum(
                    int(drawer.get("count") or 1)
                    for module in modules
                    for drawer in (module.get("drawers") or [])
                    if isinstance(drawer, dict)
                ),
            }
            counts = {}
            for field in ("modules", "doors", "drawers"):
                tp = min(predicted[field], truth[field])
                fp = max(0, predicted[field] - truth[field])
                fn = max(0, truth[field] - predicted[field])
                precision = tp / (tp + fp) if tp + fp else 0.0
                recall = tp / (tp + fn) if tp + fn else 0.0
                f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
                counts[field] = {
                    "predicted": predicted[field],
                    "confirmed": truth[field],
                    "false": fp,
                    "missed": fn,
                    "f1_count": round(f1, 4),
                }
            summary = {}
            if summary_path.is_file():
                try:
                    summary = json.loads(summary_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    summary = {}
            rows.append({
                "project": project,
                "source_image": next(
                    (
                        name for name in ("source.jpg", "source.png", "candidate_0.png", "candidate_1.jpeg")
                        if (folder / name).is_file()
                    ),
                    None,
                ),
                "answer_file": str(path.relative_to(ROOT)),
                "answer_model": payload.get("model"),
                "counts": counts,
                "manual_corrections": (summary.get("corrections") or {}),
            })
    return {
        "note": (
            "Три сохранённых ответа по исходным изображениям REAL-01…03 "
            "сверены с CONFIRMED.json (подтверждённый менеджером состав). "
            "Координатной разметки в CONFIRMED.json нет, поэтому bbox-F1 не "
            "считается; F1 по количеству — диагностическая, не целевая."
        ),
        "rows": rows,
    }


def _image_by_key(key: str) -> str | None:
    if not INPUT_IMAGES.is_dir():
        return None
    for path in INPUT_IMAGES.iterdir():
        if not path.is_file():
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        except OSError:
            continue
        if digest == key:
            return str(path.relative_to(ROOT))
    return None


def _evaluate_original_five() -> dict[str, Any]:
    payload = json.loads(SAVED_EXAMPLES.read_text(encoding="utf-8"))
    rows = []
    for example in payload.get("examples") or []:
        raw = example.get("raw_observation") or {}
        labels = example.get("labels") or {}
        width_label = labels.get("width_mm")
        width_pred = raw.get("total_width_mm")
        result = reprocess_observation(
            raw,
            width_mm=width_label,
            height_mm=None,
            depth_mm=560,
            row_heights={"lower": 716, "upper": 596, "penal": 2500},
            zone_type=raw.get("zone_type"),
        )
        provenance = result.get("provenance") or {}
        recognized_doors = int(
            (provenance.get("recognized") or {}).get("doors") or 0
        )
        all_doors = sum(
            int((module.get("facades") or {}).get("count") or 0)
            for module in result.get("modules") or []
        )
        door_label = labels.get("doors")
        width_error = None
        if isinstance(width_label, (int, float)) and width_label > 0 and isinstance(width_pred, (int, float)) and width_pred > 0:
            width_error = round(abs(width_pred - width_label) / width_label, 4)
        rows.append({
            "id": example.get("id"),
            "image": _image_by_key(str(example.get("image_key") or "")),
            "source": "сохранённый raw_observation из data/recognition_cache",
            "width_label_mm": width_label,
            "width_predicted_mm": width_pred,
            "width_relative_error": width_error,
            "doors_label": door_label,
            "doors_recognized": recognized_doors,
            "doors_with_proposals": all_doors,
            "door_error": (
                recognized_doors - int(door_label)
                if isinstance(door_label, (int, float)) else None
            ),
            "modules": len(result.get("modules") or []),
            "objects": len(result.get("objects") or []),
            "lost_after_grouping": (result.get("observation_accounting") or {}).get("lost_after_grouping"),
            "provenance": provenance,
        })
    measured_widths = [
        row["width_relative_error"] for row in rows
        if row["width_relative_error"] is not None
    ]
    measured_doors = [
        row for row in rows if row["door_error"] is not None
    ]
    return {
        "count": len(rows),
        "note": (
            "Пять оригинальных листов альбома (0001, 0002, 0004, 0010, 0011), "
            "не SVG, сформированные из B3D; использованы сохранённые ответы, "
            "сети нет. Координатной bbox-разметки для этих листов нет."
        ),
        "rows": rows,
        "summary": {
            "width_measured": len(measured_widths),
            "width_mae_relative": (
                round(sum(measured_widths) / len(measured_widths), 4)
                if measured_widths else None
            ),
            "door_measured": len(measured_doors),
            "door_exact": sum(
                1 for row in measured_doors if row["door_error"] == 0
            ),
            "door_false": sum(
                max(0, row["door_error"]) for row in measured_doors
            ),
            "door_missed": sum(
                max(0, -row["door_error"]) for row in measured_doors
            ),
            "total_lost_after_grouping": sum(
                int(row.get("lost_after_grouping") or 0) for row in rows
            ),
        },
        "real_projects_available": sorted(_saved_structured_answers()),
        "limitation": (
            "Исходные проекты дизайнеров .sto не изменялись; пригодных "
            "сохранённых ответов моделей по ним в рабочем каталоге только "
            "для REAL-01…REAL-03 (data/real_projects, каталог не в Git). "
            "Ещё два оригинальных проекта с сохранёнными ответами не найдены."
        ),
    }


def main() -> int:
    reference = _verify_reference()
    validation = _evaluate_validation()
    originals = _evaluate_original_five()
    real_originals = _evaluate_real_originals()
    payload = {
        "date": date(2026, 12, 17).isoformat(),
        "network_calls": 0,
        "new_paid_requests": 0,
        "reference_check": reference,
        "validation_sample": validation,
        "original_five_sheets": originals,
        "real_original_projects": real_originals,
        "criteria": {
            "reference_markup_verified": reference["verified"],
            "validation_saved_answers_evaluated": False,
            "five_original_sheets_with_saved_answers": originals["count"] == 5,
            "five_original_designer_projects_with_saved_answers": (
                len(originals["real_projects_available"]) >= 5
            ),
            "f1_target_95_declared_met": False,
        },
        "note": (
            "Цель F1 ≥95% не объявляется выполненной: часть сохранённых "
            "ответов отсутствует, координатная разметка оригинальных листов "
            "не размечена, новые платные запросы не выполнялись."
        ),
    }
    OUTPUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Этап 8 — независимые испытания (сохранённые ответы)",
        "",
        "**Дата:** 2026-12-17 · **Сетевых вызовов:** 0 · **Платных запросов:** 0",
        "",
        "## Проверка эталонной разметки пяти листов",
        "",
        f"Пересборка из B3D-геометрии совпала с фикстурой: "
        f"**{'да' if reference['verified'] else 'нет'}**.",
        "",
        "| Лист | Корпуса | Фасады | Проверка |",
        "|---|---:|---:|---|",
    ]
    for row in reference["samples"]:
        lines.append(
            f"| {row['id']} | {row['objects']} | {row['fronts']} | "
            f"{'OK' if row['verified'] else '; '.join(row['issues'])} |"
        )
    lines += [
        "",
        "## Пять листов: сохранённые ответы моделей",
        "",
        "| Лист | Статус | Причина |",
        "|---|---|---|",
    ]
    for sample in validation["samples"]:
        lines.append(
            f"| {sample['id']} | {sample['status']} | "
            f"{sample['why_not_comparable']} |"
        )
    lines += [
        "",
        "Сохранённые ответы по исходным изображениям (не по SVG из B3D):",
        "",
        "| Проект | Модель | Корпуса F1 по количеству | Двери F1 по количеству | Ящики F1 по количеству |",
        "|---|---|---:|---:|---:|",
    ]
    for row in real_originals["rows"]:
        counts = row["counts"]
        lines.append(
            f"| {row['project']} | {row['answer_model']} | "
            f"{counts['modules']['f1_count']} | {counts['doors']['f1_count']} | "
            f"{counts['drawers']['f1_count']} |"
        )
    summary = originals["summary"]
    lines += [
        "",
        "## Пять оригинальных листов (не SVG из B3D)",
        "",
        originals["note"],
        "",
        "| Лист | Изображение | Ширина ошибка | Двери распознано / метка | Потери после группировки |",
        "|---|---|---:|---|---:|",
    ]
    for row in originals["rows"]:
        image = row["image"] or "—"
        width_error = (
            f"{row['width_relative_error']:.1%}"
            if row["width_relative_error"] is not None else "—"
        )
        doors = (
            f"{row['doors_recognized']} / {row['doors_label']}"
            if row["doors_label"] is not None
            else f"{row['doors_recognized']} / —"
        )
        lines.append(
            f"| {row['id']} | {image} | {width_error} | {doors} | "
            f"{row['lost_after_grouping']} |"
        )
    lines += [
        "",
        f"Ошибка ширины (MAE по доступным): {summary['width_mae_relative']}. "
        f"Двери: точных {summary['door_exact']} из {summary['door_measured']}, "
        f"лишних {summary['door_false']}, пропущенных {summary['door_missed']}. "
        f"Потерь после группировки: {summary['total_lost_after_grouping']}.",
        "",
        "## Ограничения",
        "",
        originals["limitation"],
        "",
        "Цель F1 ≥95% **не объявляется выполненной**: для части листов нет "
        "сохранённых сырых ответов, у оригинальных листов нет bbox-эталона, "
        "новые платные запросы не выполнялись. Машинный результат: "
        "`STAGE8_INDEPENDENT_EVAL_2026-12-17.json`.",
        "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("reference verified:", reference["verified"])
    print("original sheets:", originals["count"], summary)
    print("output:", OUTPUT_JSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
