"""P0-02: офлайн-план и один ограниченный сетевой эксперимент E2E-03.

Без флага --run-network скрипт ничего не вызывает в сети: печатает план
кропов и проверяет, что запросов будет не больше числа корпусов.

С флагом --run-network выполняется ровно один запрос на корпус (не более
шести для E2E-03), без повторов и фолбэков. Результат и стоимость
сохраняются в docs/sales_rules/STAGE7_TWO_LEVEL_EXPERIMENT_2026-12-16.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_replay import reprocess_observation  # noqa: E402
from app.services.recognition_two_level import (  # noqa: E402
    build_crop_plan,
    make_single_request_crop_analyzer,
    run_two_level,
)

FIXTURE = ROOT / "tests" / "fixtures" / "recognition" / "e2e03_observation.json"
DEFAULT_IMAGE = (
    ROOT / "data" / "recognition_diagnostics"
    / "20261216T103113-cf38a251" / "files" / "source_page.png"
)
OUTPUT = ROOT / "docs" / "sales_rules" / "STAGE7_TWO_LEVEL_EXPERIMENT_2026-12-16.json"
WORK_DIR = ROOT / "temp" / "stage7_two_level"


def _comparison(raw: dict[str, Any], *, label: str) -> dict[str, Any]:
    result = reprocess_observation(
        raw,
        width_mm=4600,
        height_mm=2470,
        depth_mm=600,
        lower_height_mm=820,
        upper_height_mm=720,
        penal_height_mm=2470,
    )
    objects = result.get("objects") or []
    return {
        "label": label,
        "status": result.get("status"),
        "carcasses": len(objects),
        "doors": sum(int(item.get("door_count") or 0) for item in objects),
        "drawers": sum(int(item.get("drawer_count") or 0) for item in objects),
        "modules": [
            {
                "type": module.get("type"),
                "width_mm": module.get("width"),
                "height_mm": module.get("height"),
                "doors": (module.get("facades") or {}).get("count"),
                "drawers": (module.get("drawers") or {}).get("count"),
                "has_glass": module.get("has_glass"),
            }
            for module in result.get("modules") or []
        ],
        "objects": [
            {
                "id": item.get("id"),
                "zone": item.get("zone"),
                "bbox_pct": item.get("bbox_pct"),
                "doors": item.get("door_count"),
                "drawers": item.get("drawer_count"),
                "children": len(item.get("children") or []),
            }
            for item in objects
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-network", action="store_true")
    parser.add_argument("--image", default=str(DEFAULT_IMAGE))
    parser.add_argument("--max-requests", type=int, default=6)
    args = parser.parse_args()

    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    image_path = Path(args.image)
    if not image_path.is_file():
        raise SystemExit(f"Изображение не найдено: {image_path}")
    plan = build_crop_plan(image_path, raw, WORK_DIR)
    plan_preview = [item.as_dict() for item in plan]
    print("План кропов:", len(plan))
    for item in plan_preview:
        print(" ", item["id"], item["crop_box_px"], "upscale", item["upscale"])
    print("Ограничение запросов:", min(len(plan), args.max_requests))

    if not args.run_network:
        print("Сеть не вызывалась. Для эксперимента добавьте --run-network.")
        return 0

    async def run() -> dict[str, Any]:
        analyzer_call, analyzer = make_single_request_crop_analyzer(
            provider="deepseek", model="deepseek-flash",
        )
        try:
            return await run_two_level(
                image_path,
                raw,
                crop_analyzer=analyzer_call,
                work_dir=WORK_DIR,
                max_requests=min(len(plan), args.max_requests),
            )
        finally:
            await analyzer.close()

    result = asyncio.run(run())
    before = _comparison(raw, label="pass1")
    after = _comparison(result["raw_observation"], label="pass1+pass2")
    report = {
        "date": "2026-12-16",
        "image": str(image_path.relative_to(ROOT)) if image_path.is_relative_to(ROOT) else str(image_path),
        "model": "deepseek-flash",
        "provider": "deepseek",
        "max_requests": min(len(plan), args.max_requests),
        "requests": result["requests"],
        "total_tokens": result["total_tokens"],
        "cost": result["cost"],
        "cost_note": result["cost_note"],
        "plan": plan_preview,
        "crops": result["crops"],
        "before": before,
        "after": after,
        "raw_observation": result["raw_observation"],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Эксперимент сохранён:", OUTPUT)
    print(
        "Запросов:", result["requests"],
        "токенов:", result["total_tokens"],
        "стоимость:", result["cost"],
    )
    print(
        "До:", before["carcasses"], before["doors"], before["drawers"],
        "После:", after["carcasses"], after["doors"], after["drawers"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
