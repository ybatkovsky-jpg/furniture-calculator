"""Разбор расхождений реальных страниц для проверки эталона технологом."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_counts import cabinet_counts

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark"
    / "BENCHMARK_30_2026-12-15.json"
)
RESP = (
    ROOT / "docs/bazis/recognition/model_benchmark/responses"
    / "first2/openai_gpt-6-luna"
)
LEGACY = ROOT / "output/v2_validation"
OUT = (
    ROOT / "docs/bazis/recognition/model_benchmark"
    / "REAL_COUNT_ERRORS_2026-12-16.json"
)
CLASSES = ("modules", "doors", "drawers", "shelves", "niches")


def _counts(prediction: dict[str, Any]) -> dict[str, int]:
    return cabinet_counts(prediction)


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rows = []
    for item in manifest["items"]:
        if item["kind"] != "real_page":
            continue
        record_path = RESP / f"{item['id']}.json"
        if not record_path.is_file():
            continue
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if not record.get("ok") or not record.get("prediction"):
            continue
        prediction = record["prediction"]
        counts = _counts(prediction)
        truth = {
            key: item["labels"].get(key)
            for key in CLASSES
        }
        mismatches = {
            key: {
                "pred": counts[key],
                "truth": int(truth[key]),
                "delta": counts[key] - int(truth[key]),
            }
            for key in CLASSES
            if truth[key] is not None and counts[key] != int(truth[key])
        }
        if not mismatches:
            continue
        page_number = item["id"].rsplit("-", 1)[-1]
        legacy_path = (
            LEGACY
            / "Альбом_чертежей_Рокоссовского-59-79"
            f"_page-{page_number}.json"
        )
        legacy = {}
        if legacy_path.is_file():
            old = json.loads(legacy_path.read_text(encoding="utf-8"))
            legacy = {
                "facades": len(old.get("facades") or []),
                "drawer_indices": old.get("drawer_indices") or [],
                "total_width_mm": old.get("total_width_mm"),
            }
        rows.append({
            "id": item["id"],
            "mismatches": mismatches,
            "pred_modules": [
                {
                    "class": module.get("class"),
                    "purpose": module.get("purpose"),
                    "doors": len(module.get("doors") or []),
                    "drawers": len(module.get("drawers") or []),
                }
                for module in prediction.get("modules") or []
            ],
            "legacy_v2": legacy,
            "needs_review": (
                "проверить классификацию двери/ящики и полноту эталона "
                "по изображению"
            ),
        })
    report = {
        "note": (
            "Расхождения счётного F1 на реальных страницах. "
            "Страница не является bbox-разметкой; отчёт нужен для "
            "проверки эталона технологом, а не для подгонки модели."
        ),
        "pages": rows,
    }
    OUT.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
