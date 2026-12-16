"""Повторная обработка уже сохранённых ответов второго прохода (без API)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_replay import reprocess_observation  # noqa: E402
from app.services.recognition_two_level import merge_two_level_raw  # noqa: E402

REPORT = ROOT / "docs" / "sales_rules" / "STAGE7_TWO_LEVEL_EXPERIMENT_2026-12-16.json"
FIXTURE = ROOT / "tests" / "fixtures" / "recognition" / "e2e03_observation.json"


def comparison(raw: dict[str, Any], label: str) -> dict[str, Any]:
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
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    crops: dict[int, dict[str, Any]] = {}
    for crop in report.get("crops") or []:
        parsed = crop.get("pass2")
        if isinstance(parsed, dict) and parsed.get("ok"):
            crops[int(crop["group_index"])] = parsed
    merged = merge_two_level_raw(raw, crops)
    report["raw_observation"] = merged
    report["before"] = comparison(raw, "pass1")
    report["after"] = comparison(merged, "pass1+pass2")
    report["offline_replay"] = {
        "note": (
            "Ответы второго прохода переобработаны локально: исправлен разбор "
            "drawer_count у ниш/панелей и конфликт pass1/pass2; новых вызовов "
            "API не было."
        ),
        "sources": merged.get("two_level_sources"),
        "facades": len(merged.get("facades") or []),
    }
    REPORT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "after:", report["after"]["carcasses"],
        report["after"]["doors"], report["after"]["drawers"],
    )
    print("sources:", merged.get("two_level_sources"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
