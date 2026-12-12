"""Независимый проход VLM с уточнением (для согласия двух проходов).

Кэш основного промпта и промпта с уточнением сбрасывается, поэтому вызов
реальный. Результат сохраняется отдельно, чтобы его можно было свести с
основным проходом через `app.services.two_pass`.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\vlm_two_pass.py ^
        --image "input_images\\..._page-0002.jpg" ^
        --out-dir temp/vlm_0002_probe ^
        --hint "Независимый проход: пересчитай двери по каждой проекции отдельно."
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("vlm_two_pass")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Независимый проход VLM")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--hint", required=True)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from app.services import recognition_cache
    from app.services.image_analyzer import UNIFIED_PROMPT_V2, GeminiImageAnalyzer

    image = Path(args.image)
    if not image.is_file():
        logger.error("Нет изображения: %s", image)
        return 1
    prompt_with_hint = f"{UNIFIED_PROMPT_V2}\n\nУТОЧНЕНИЕ: {args.hint}"
    removed = recognition_cache.clear(image, prompt_with_hint)
    logger.info("Кэш уточнённого промпта сброшен: %s", removed)

    started = time.perf_counter()
    analyzer = GeminiImageAnalyzer()

    async def _run() -> tuple[Any, ...]:
        try:
            return await analyzer.analyze_page(image, return_meta=True, hint=args.hint)
        finally:
            await analyzer.close()

    modules, zone, materials, confidence, meta = asyncio.run(_run())
    payload = {
        "image": str(image),
        "hint": args.hint,
        "seconds": round(time.perf_counter() - started, 3),
        "modules": len(modules),
        "zone": zone,
        "confidence": confidence,
        "materials": materials,
        "meta": {
            "total_width_mm": meta.get("total_width_mm"),
            "door_count": meta.get("door_count"),
            "drawer_count": meta.get("drawer_count"),
            "quality_score": meta.get("quality_score"),
            "quality_flags": meta.get("quality_flags"),
            "from_cache": meta.get("from_cache", False),
        },
        "modules_payload": [
            {
                "type": getattr(module, "type", None),
                "width": getattr(module, "width", None),
                "depth": getattr(module, "depth", None),
                "height": getattr(module, "height", None),
                "quantity": getattr(module, "quantity", 1),
                "facades": {
                    "count": (
                        int(module.facades.get("count") or 0)
                        if isinstance(module.facades, dict)
                        else int(getattr(module.facades, "count", 0) or 0)
                    ),
                },
            }
            for module in modules
        ],
    }
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Результат: %s", out / "result.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
