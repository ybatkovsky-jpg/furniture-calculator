"""Честная оценка реальных страниц по количествам объектов.

Это не bbox-F1: на 10 реальных страницах есть только счётные эталоны
части классов. Отчёт фиксирует фактический разрыв перед разметкой.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark"
    / "BENCHMARK_30_2026-12-15.json"
)
RESP = (
    ROOT / "docs/bazis/recognition/model_benchmark/responses"
    / "first2/openai_gpt-6-luna"
)
OUT = (
    ROOT / "docs/bazis/recognition/model_benchmark"
    / "REAL_COUNT_F1_2026-12-16.json"
)
CLASS_FIELD = {
    "modules": "modules",
    "doors": "doors",
    "drawers": "drawers",
    "shelves": "shelves",
    "niches": "niches",
}


def _prediction_counts(prediction: dict[str, Any]) -> dict[str, int]:
    counts = {key: 0 for key in CLASS_FIELD}
    for module in prediction.get("modules") or []:
        # Перегородка/кровать/стеновая панель — не корпусной модуль.
        # Класс other не должен раздувать счётчик мебели.
        if str(module.get("class") or "").casefold() == "other":
            continue
        counts["modules"] += 1
        for key in ("doors", "drawers", "shelves", "niches"):
            counts[key] += int(
                sum(
                    child.get("count", 1)
                    for child in module.get(key) or []
                    if isinstance(child, dict)
                )
            )
    return counts


def _count_f1(
    pairs: list[tuple[int, int]],
) -> dict[str, float | int | None]:
    tp = sum(min(pred, truth) for pred, truth in pairs)
    fp = sum(max(pred - truth, 0) for pred, truth in pairs)
    fn = sum(max(truth - pred, 0) for pred, truth in pairs)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0.0
    )
    if tp + fp + fn == 0:
        return {
            "pages": len(pairs),
            "tp": tp, "fp": fp, "fn": fn,
            "precision": None, "recall": None, "f1": None,
            "note": "нет положительных эталонных/предсказанных объектов",
        }
    return {
        "pages": len(pairs),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    pairs: dict[str, list[tuple[int, int]]] = defaultdict(list)
    pages = []
    for item in manifest["items"]:
        if item["kind"] != "real_page":
            continue
        record_path = RESP / f"{item['id']}.json"
        if not record_path.is_file():
            continue
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if not record.get("ok") or not record.get("prediction"):
            continue
        counts = _prediction_counts(record["prediction"])
        labels = item["labels"]
        page_rows = {}
        for label_key, count_key in CLASS_FIELD.items():
            truth = labels.get(label_key)
            if truth is None:
                continue
            pairs[count_key].append((counts[label_key], int(truth)))
            page_rows[count_key] = {
                "pred": counts[label_key],
                "truth": int(truth),
            }
        if page_rows:
            pages.append({
                "id": item["id"],
                "counts": page_rows,
            })
    report = {
        "note": (
            "Счётный F1 по доступным эталонам 10 реальных страниц. "
            "Это не bbox-F1: объектные координаты на реальных листах "
            "не размечены; страницы с None исключены по классу. "
            "Модули класса other (кровать/перегородка/стеновая панель) "
            "не считаются корпусной мебелью."
        ),
        "classes": {
            key: _count_f1(values)
            for key, values in pairs.items()
        },
        "pages": pages,
    }
    OUT.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(report["classes"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
