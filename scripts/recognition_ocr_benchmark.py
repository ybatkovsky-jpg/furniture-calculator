"""OCR-замер габарита на эталонном наборе (Tesseract/GLM fallback)."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.dim_ocr import extract_dimension_numbers, select_total_width

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark/BENCHMARK_30_2026-12-15.json"
)
OUT = (
    ROOT / "docs/bazis/recognition/model_benchmark/OCR_benchmark.json"
)


async def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rows = []
    for index, item in enumerate(manifest["items"], start=1):
        image = ROOT / item["image"]
        expected = item["labels"].get("width_mm")
        started = time.perf_counter()
        candidates = await extract_dimension_numbers(image)
        width, confidence = select_total_width(candidates, 0)
        elapsed = round(time.perf_counter() - started, 3)
        error = None
        if expected and width:
            error = abs(float(width) - float(expected)) / float(expected)
        rows.append({
            "item_id": item["id"],
            "kind": item["kind"],
            "expected_width_mm": expected,
            "ocr_width_mm": width,
            "confidence": confidence,
            "relative_error": (
                round(error, 5) if error is not None else None
            ),
            "seconds": elapsed,
            "candidates": len(candidates),
        })
        print(item["id"], width, expected, error, flush=True)
    measured = [
        row for row in rows if row["relative_error"] is not None
    ]
    OUT.write_text(
        json.dumps({
            "rows": rows,
            "measured": len(measured),
            "exact_within_2pct": sum(
                1 for row in measured if row["relative_error"] <= 0.02
            ),
            "mean_relative_error": round(
                sum(row["relative_error"] for row in measured)
                / len(measured), 5
            ) if measured else None,
            "median_seconds": sorted(
                row["seconds"] for row in rows
            )[len(rows) // 2] if rows else None,
        }, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    asyncio.run(main())
