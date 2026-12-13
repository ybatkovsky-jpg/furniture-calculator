"""Сквозной прогон: изображение → VLM → смета → три варианта КП.

Настоящий вызов провайдера (без моков). Кэш по умолчанию сбрасывается для
выбранной картинки, чтобы результат был получен сейчас, а не взят из
прошлого прогона; флаг `--use-cache` оставляет кэш.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\vlm_end_to_end.py ^
        --image "input_images\\..._page-0002.jpg" --out-dir temp/vlm_0002 --fresh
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

logger = logging.getLogger("vlm_end_to_end")

DEFAULT_OUT = Path("temp") / "vlm_end_to_end"


def _module_dict(module: Any) -> dict[str, Any]:
    from app.services.recognition_cache import module_to_dict

    return module_to_dict(module)


def _default_materials() -> tuple[dict, dict]:
    from app.web.server import default_materials

    return default_materials()


def run(image: Path, out_dir: Path, *, zone: str | None, fresh: bool) -> dict[str, Any]:
    from app.domain.estimate import PriceCatalog
    from app.services import recognition_cache
    from app.services.calc_engine import calculate_full_cost
    from app.services.calculation_persist import quote_from_result
    from app.services.image_analyzer import UNIFIED_PROMPT_V2, GeminiImageAnalyzer
    from app.services.kp_variants import _catalog, build_variants
    from app.services.price_book import load_price_book_sync
    from app.web.server import DB_PATH

    if fresh:
        removed = recognition_cache.clear(image, UNIFIED_PROMPT_V2)
        logger.info("Кэш сброшен: %s записей", removed)

    result: dict[str, Any] = {"image": str(image), "fresh": fresh, "started_at": time.time()}
    started = time.perf_counter()
    analyzer = GeminiImageAnalyzer()

    async def _recognize() -> tuple:
        try:
            return await analyzer.analyze_page(image, return_meta=True)
        finally:
            await analyzer.close()

    modules, zone_type, materials, confidence, meta = asyncio.run(_recognize())
    recognition_s = time.perf_counter() - started
    module_dicts = [_module_dict(module) for module in modules]
    result["recognition"] = {
        "seconds": round(recognition_s, 3),
        "modules": len(modules),
        "zone": zone_type,
        "confidence": confidence,
        "materials": materials,
        "meta": {
            "total_width_mm": meta.get("total_width_mm"),
            "door_count": meta.get("door_count"),
            "drawer_count": meta.get("drawer_count"),
            "quality_score": meta.get("quality_score"),
            "quality_flags": meta.get("quality_flags"),
            "critical": meta.get("critical"),
            "image_flags": meta.get("image_flags"),
            "from_cache": meta.get("from_cache", False),
            "provider": meta.get("provider"),
        },
        "modules_payload": module_dicts,
    }
    if not modules:
        result["status"] = "no_modules"
        result["total_seconds"] = round(time.perf_counter() - started, 3)
        return result

    calc_started = time.perf_counter()
    default_materials, default_hardware = _default_materials()
    from app.services.completeness import check_modules

    completeness = check_modules(module_dicts, default_hardware)
    result["completeness"] = completeness
    price_book = load_price_book_sync(DB_PATH)
    cost = calculate_full_cost(
        module_dicts,
        default_materials,
        default_hardware,
        [],
        zone_type=zone or zone_type,
        price_book=price_book,
    )
    calculation_s = time.perf_counter() - calc_started
    quote = quote_from_result(
        cost, reason="vlm-end-to-end", price_catalog=PriceCatalog()
    )
    result["estimate"] = {
        "seconds": round(calculation_s, 3),
        "cost_price": round(cost.cost_breakdown.cost_price, 2),
        "final_cash": round(cost.cost_breakdown.final_cash, 2),
        "final_noncash": round(cost.total_noncash, 2),
        "can_issue_kp": bool(cost.can_issue_kp) and not bool(meta.get("critical")),
        "missing_prices": list(cost.missing_prices or [])[:20],
        "quote_id": quote.get("quote_id"),
    }

    variants_started = time.perf_counter()
    variants = build_variants(
        module_dicts,
        zone_type=zone or zone_type,
        catalog=_catalog(),
        price_book=price_book,
    )
    result["variants"] = {
        "seconds": round(time.perf_counter() - variants_started, 3),
        "count": len(variants),
        "rows": [variant.as_dict() for variant in variants],
    }
    result["total_seconds"] = round(time.perf_counter() - started, 3)
    result["status"] = "ok"

    if variants:
        from app.services.kp_pdf import build_kp_pdf

        pdf_path = out_dir / "Коммерческое предложение.pdf"
        build_kp_pdf(
            pdf_path,
            client="Демонстрационный проект",
            variants=variants,
            company={"name": "ПРО МЕБЕЛЬ", "tagline": "Корпусная мебель на заказ"},
            images=None,
        )
        result["kp_pdf"] = str(pdf_path)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Изображение → смета → КП")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT))
    parser.add_argument("--zone", default=None)
    parser.add_argument("--fresh", action="store_true", help="Сбросить кэш распознавания")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    image = Path(args.image)
    if not image.is_file():
        logger.error("Нет изображения: %s", image)
        return 1
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = run(image, out_dir, zone=args.zone, fresh=args.fresh)
    output = out_dir / "result.json"
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Результат: %s", output)
    return 0 if result.get("status") == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
