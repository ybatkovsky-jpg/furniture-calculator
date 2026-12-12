"""P2: анализ отдельных модулей по полному bbox (метод B).

Режет изображение по bbox модулей (x/y/w/h в процентах) и распознаёт каждый
фрагмент отдельно. Суммирует двери/модули и сравнивает с глобальным
результатом. Без полного bbox скрипт не выдумывает координаты.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\module_probe.py ^
        --image ... --result temp/vlm_0001/result.json --out-dir temp/module_probe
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

logger = logging.getLogger("module_probe")


def crop_boxes(image: Any, modules: list[dict[str, Any]], out_dir: Path) -> list[dict[str, Any]]:
    """Вырезать модули с complete bbox. Без y/h — пропустить."""
    width, height = image.size
    result = []
    for index, module in enumerate(modules):
        bbox = module.get("bbox") or {}
        if not bbox.get("complete"):
            result.append({"index": index, "status": "no_full_bbox"})
            continue
        left = int(round(float(bbox["x"]) / 100 * width))
        top = int(round(float(bbox["y"]) / 100 * height))
        right = int(round((float(bbox["x"]) + float(bbox["w"])) / 100 * width))
        bottom = int(round((float(bbox["y"]) + float(bbox["h"])) / 100 * height))
        left, top = max(0, left), max(0, top)
        right, bottom = min(width, right), min(height, bottom)
        if right <= left or bottom <= top:
            result.append({"index": index, "status": "empty_crop"})
            continue
        path = out_dir / f"module_{index}.jpg"
        image.crop((left, top, right, bottom)).save(path, format="JPEG", quality=92)
        result.append(
            {
                "index": index,
                "status": "cropped",
                "path": str(path),
                "bbox": bbox,
                "crop_px": [left, top, right, bottom],
            }
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Анализ отдельных модулей")
    parser.add_argument("--image", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--max-modules", type=int, default=20)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from PIL import Image

    from app.services.image_analyzer import GeminiImageAnalyzer

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(Path(args.result).read_text(encoding="utf-8-sig"))
    modules = (data.get("recognition") or {}).get("modules_payload") or []
    image = Image.open(args.image).convert("RGB")
    crops = crop_boxes(image, modules[: args.max_modules], out_dir)
    analyzer = GeminiImageAnalyzer()
    results = []
    started = time.perf_counter()

    async def _run() -> None:
        try:
            for item in crops:
                if item["status"] != "cropped":
                    results.append(item)
                    continue
                recognition_started = time.perf_counter()
                found, zone, materials, confidence, meta = await analyzer.analyze_page(
                    item["path"],
                    return_meta=True,
                    hint="Это фрагмент одного модуля: посчитай двери и ящики только внутри.",
                )
                results.append(
                    {
                        **item,
                        "modules": len(found),
                        "doors": int(meta.get("door_count") or 0),
                        "drawers": meta.get("drawer_count"),
                        "zone": zone,
                        "confidence": confidence,
                        "seconds": round(time.perf_counter() - recognition_started, 3),
                    }
                )
        finally:
            await analyzer.close()

    asyncio.run(_run())
    payload = {
        "global_modules": len(modules),
        "cropped": sum(1 for item in results if item["status"] == "cropped"),
        "doors_sum": sum(int(item.get("doors") or 0) for item in results),
        "modules_sum": sum(int(item.get("modules") or 0) for item in results),
        "seconds": round(time.perf_counter() - started, 3),
        "items": results,
    }
    (out_dir / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(
        "Модулей: %s; вырезано: %s; двери: %s",
        payload["global_modules"],
        payload["cropped"],
        payload["doors_sum"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
