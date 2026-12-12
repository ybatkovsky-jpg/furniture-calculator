"""Метод C: анализ отдельных областей изображения в исходном разрешении.

Режет лист на сетку (по умолчанию 2×2), каждый фрагмент отправляет в VLM
отдельным вызовом, суммирует двери и модули. Это честный эксперимент:
фрагменты могут разрезать дверь, поэтому результат сравнивается с целым
листом, а не объявляется лучше.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\region_recognition.py ^
        --image "input_images\\..._page-0001.jpg" --out-dir temp/region_0001 --grid 2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("region_recognition")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Региональный анализ VLM")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--grid", type=int, default=2)
    parser.add_argument("--hint", default="Фрагмент листа: посчитай двери и модули только в этом фрагменте.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from PIL import Image

    from app.services import recognition_cache
    from app.services.image_analyzer import UNIFIED_PROMPT_V2, GeminiImageAnalyzer

    image_path = Path(args.image)
    if not image_path.is_file():
        logger.error("Нет изображения: %s", image_path)
        return 1
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    image = Image.open(image_path).convert("RGB")
    grid = max(1, min(4, args.grid))
    width, height = image.size
    cells = []
    for row in range(grid):
        for column in range(grid):
            left = column * width // grid
            upper = row * height // grid
            right = (column + 1) * width // grid
            lower = (row + 1) * height // grid
            crop = image.crop((left, upper, right, lower))
            cell_path = out_dir / f"cell_{row}_{column}.jpg"
            crop.save(cell_path, format="JPEG", quality=92)
            cells.append((row, column, cell_path))

    analyzer = GeminiImageAnalyzer()
    results = []
    started = time.perf_counter()

    async def _run() -> None:
        try:
            for row, column, cell_path in cells:
                prompt = f"{UNIFIED_PROMPT_V2}\n\nУТОЧНЕНИЕ: {args.hint}"
                recognition_cache.clear(cell_path, prompt)
                cell_started = time.perf_counter()
                modules, zone, _materials, confidence, meta = await analyzer.analyze_page(
                    cell_path, return_meta=True, hint=args.hint
                )
                results.append(
                    {
                        "row": row,
                        "column": column,
                        "seconds": round(time.perf_counter() - cell_started, 3),
                        "modules": len(modules),
                        "doors": meta.get("door_count") or 0,
                        "width_mm": meta.get("total_width_mm"),
                        "zone": zone,
                        "confidence": confidence,
                        "quality_flags": meta.get("quality_flags") or [],
                    }
                )
        finally:
            await analyzer.close()

    asyncio.run(_run())
    payload = {
        "image": str(image_path),
        "grid": grid,
        "calls": len(results),
        "seconds": round(time.perf_counter() - started, 3),
        "doors_sum": sum(item["doors"] for item in results),
        "modules_sum": sum(item["modules"] for item in results),
        "cells": results,
    }
    (out_dir / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Результат: %s", out_dir / "result.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
