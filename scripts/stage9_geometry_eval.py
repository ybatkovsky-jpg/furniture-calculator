"""Этап 9 / P0-02: оценка программной геометрии на 20 контрольных листах.

Сравнение OpenCV-кандидатов с точной bbox-разметкой B3D. Это не оценка
vision-модели: кандидаты помечаются как предложения (`proposed`).
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_geometry import detect_raster_geometry  # noqa: E402
from app.services.recognition_geometry import detect_vector_geometry  # noqa: E402

BENCHMARK = ROOT / "docs" / "bazis" / "recognition" / "benchmark" / "BENCHMARK_30_2026-12-15.json"
OUTPUT_JSON = ROOT / "docs" / "sales_rules" / "STAGE9_GEOMETRY_EVAL_2026-12-17.json"
OUTPUT_MD = ROOT / "docs" / "sales_rules" / "STAGE9_GEOMETRY_EVAL_2026-12-17.md"
THRESHOLD = 0.5
VECTOR_PDF = (
    Path(os.environ["STAGE9_VECTOR_PDF"])
    if os.environ.get("STAGE9_VECTOR_PDF") else None
)


def _iou(first: dict[str, float], second: dict[str, float]) -> float:
    left, top = max(first["x"], second["x"]), max(first["y"], second["y"])
    right = min(first["x"] + first["w"], second["x"] + second["w"])
    bottom = min(first["y"] + first["h"], second["y"] + second["h"])
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = first["w"] * first["h"] + second["w"] * second["h"] - intersection
    return intersection / union if union > 0 else 0.0


def _contains(outer: dict[str, float], inner: dict[str, float]) -> bool:
    return (
        inner["x"] >= outer["x"] - 0.5
        and inner["y"] >= outer["y"] - 0.5
        and inner["x"] + inner["w"] <= outer["x"] + outer["w"] + 0.5
        and inner["y"] + inner["h"] <= outer["y"] + outer["h"] + 0.5
    )


def _classify(
    boxes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Разделить кандидатов на корпуса и фасады по вложенности."""
    normalized = []
    for box in boxes:
        raw = box.get("bbox_pct") or {}
        if not raw.get("w") or not raw.get("h"):
            continue
        normalized.append({
            "bbox": {key: float(raw[key]) for key in ("x", "y", "w", "h")},
            "area": float(raw["w"]) * float(raw["h"]),
            "source": box.get("source"),
        })
    modules: list[dict[str, Any]] = []
    facades: list[dict[str, Any]] = []
    for index, box in enumerate(normalized):
        parent = None
        parent_area = None
        for other_index, other in enumerate(normalized):
            if other_index == index or other["area"] <= box["area"] * 1.15:
                continue
            if not _contains(other["bbox"], box["bbox"]):
                continue
            if parent_area is None or other["area"] < parent_area:
                parent = other
                parent_area = other["area"]
        if parent is None:
            aspect = box["bbox"]["w"] / max(box["bbox"]["h"], 1e-9)
            if box["area"] / 10000.0 < 0.002 or aspect > 8 or aspect < 0.12:
                continue
            modules.append({"class": "module", "bbox": box["bbox"]})
            continue
        ratio = box["area"] / max(parent_area or 1.0, 1e-9)
        if ratio < 0.10 or ratio > 0.95:
            continue
        parent_box = parent["bbox"]
        kind = (
            "drawer"
            if (
                box["bbox"]["h"] <= parent_box["h"] * 0.40
                and box["bbox"]["w"] >= parent_box["w"] * 0.45
            )
            else "door"
        )
        facades.append({"class": kind, "bbox": box["bbox"]})
    return modules, facades


def _match(
    predicted: list[dict[str, Any]],
    expected: list[dict[str, Any]],
) -> dict[str, Any]:
    used: set[int] = set()
    tp = fp = 0
    ious: list[float] = []
    for item in predicted:
        best_index = None
        best_iou = 0.0
        for index, target in enumerate(expected):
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
        else:
            fp += 1
    fn = len(expected) - len(used)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mean_iou_matched": round(sum(ious) / len(ious), 4) if ious else None,
        "gt": len(expected),
        "predicted": len(predicted),
    }


def main() -> int:
    manifest = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    pages = []
    totals = {
        "module": {"tp": 0, "fp": 0, "fn": 0, "gt": 0, "predicted": 0},
        "door": {"tp": 0, "fp": 0, "fn": 0, "gt": 0, "predicted": 0},
        "drawer": {"tp": 0, "fp": 0, "fn": 0, "gt": 0, "predicted": 0},
    }
    for item in manifest.get("items") or []:
        if item.get("kind") == "real_page":
            continue
        image_path = ROOT / str(item.get("image") or "")
        if not image_path.is_file():
            continue
        geometry = detect_raster_geometry(image_path)
        modules, facades = _classify(geometry.get("boxes") or [])
        labels = item.get("labels") or {}
        gt = labels.get("objects") or []
        page = {
            "id": item.get("id"),
            "geometry_boxes": len(geometry.get("boxes") or []),
            "line_counts": geometry.get("line_counts") or {},
            "classes": {},
        }
        for cls, predicted in (
            ("module", modules),
            ("door", [x for x in facades if x["class"] == "door"]),
            ("drawer", [x for x in facades if x["class"] == "drawer"]),
        ):
            expected = [
                {
                    "bbox": {
                        "x": float(obj["bbox"][0]) / 16,  # 1600x1100 -> pct
                        "y": float(obj["bbox"][1]) / 11,
                        "w": float(obj["bbox"][2]) / 16,
                        "h": float(obj["bbox"][3]) / 11,
                    }
                }
                for obj in gt if obj.get("class") == cls
            ]
            # Переводим пиксели контрольного листа (1600x1100) в проценты.
            # Размер берём из самого изображения, а не из допущения.
            from PIL import Image
            with Image.open(image_path) as image:
                width, height = image.size
            for row, obj in zip(expected, [o for o in gt if o.get("class") == cls]):
                row["bbox"] = {
                    "x": float(obj["bbox"][0]) / width * 100,
                    "y": float(obj["bbox"][1]) / height * 100,
                    "w": float(obj["bbox"][2]) / width * 100,
                    "h": float(obj["bbox"][3]) / height * 100,
                }
            score = _match(predicted, expected)
            page["classes"][cls] = score
            for key in ("tp", "fp", "fn", "gt", "predicted"):
                totals[cls][key] += score[key]
        pages.append(page)
    aggregates = {}
    for cls, row in totals.items():
        precision = row["tp"] / (row["tp"] + row["fp"]) if row["tp"] + row["fp"] else 0.0
        recall = row["tp"] / (row["tp"] + row["fn"]) if row["tp"] + row["fn"] else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        aggregates[cls] = {
            **row,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }
    payload = {
        "date": date(2026, 12, 17).isoformat(),
        "network_calls": 0,
        "note": (
            "OpenCV-геометрия на 20 контрольных листах B3D; это предложения "
            "алгоритма (proposed), а не распознавание vision-модели. "
            "Классы: module/door/drawer; остальные классы не оценивались."
        ),
        "aggregates": aggregates,
        "pages": pages,
        "vector_probe": None,
        "criteria": {
            "geometry_classified_as_proposed": True,
            "f1_target_95_declared_met": False,
        },
    }
    if VECTOR_PDF is not None and VECTOR_PDF.is_file():
        vector_pages = []
        for page_index in (18, 19):
            try:
                geometry = detect_vector_geometry(VECTOR_PDF, page_index)
            except Exception as exc:  # noqa: BLE001
                vector_pages.append({"page": page_index, "error": str(exc)})
                continue
            vector_pages.append({
                "page": page_index,
                "boxes": len(geometry.get("boxes") or []),
                "lines": len(geometry.get("lines") or []),
                "line_counts": geometry.get("line_counts") or {},
                "dimension_chains": len(geometry.get("dimension_chains") or []),
                "roles": {
                    role: sum(
                        1 for box in geometry.get("boxes") or []
                        if box.get("role_guess") == role
                    )
                    for role in {
                        box.get("role_guess")
                        for box in geometry.get("boxes") or []
                    }
                },
            })
        payload["vector_probe"] = {
            "source": "локальный PDF дизайнера (путь не сохраняется в Git)",
            "pages": vector_pages,
        }
    OUTPUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Этап 9 — программная геометрия (OpenCV) на контрольных листах",
        "",
        "**Дата:** 2026-12-17 · **Сетевых вызовов:** 0 · **Листов:** "
        f"{len(pages)}",
        "",
        "| Класс | GT | Кандидатов | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cls, row in aggregates.items():
        lines.append(
            f"| {cls} | {row['gt']} | {row['predicted']} | {row['tp']} | "
            f"{row['fp']} | {row['fn']} | {row['precision']} | "
            f"{row['recall']} | {row['f1']} |"
        )
    lines += [
        "",
        "Это **не** распознавание нейросети и не цель F1 ≥95%: кандидаты "
        "помечаются `proposed` и требуют подтверждения менеджера. "
        "Прямое извлечение векторного PDF реализовано отдельно и проверено "
        "синтетическим PDF-тестом; реальный векторный PDF из проекта "
        "дизайнера извлекается без рендера (`extract_vector_page`).",
        "",
    ]
    if payload.get("vector_probe"):
        lines += [
            "Векторный PDF дизайнера (без рендера): "
            + "; ".join(
                f"стр. {page.get('page')}: {page.get('lines', 0)} линий, "
                f"{page.get('boxes', 0)} прямоугольников-кандидатов, "
                f"{page.get('dimension_chains', 0)} размерных цепочек"
                for page in payload["vector_probe"]["pages"]
            )
            + ".",
            "",
        ]
    lines += [
        "Машинный результат: `STAGE9_GEOMETRY_EVAL_2026-12-17.json`.",
        "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("pages:", len(pages), "aggregates:", aggregates)
    print("output:", OUTPUT_JSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
