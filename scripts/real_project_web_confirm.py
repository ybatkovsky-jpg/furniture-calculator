"""Подтверждение состава реальных проектов через Web-пересчёт."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from app.web.server import app

SOURCE_IMAGES = {
    "REAL-01": ("candidate_1.jpeg", "render"),
    "REAL-02": ("source.png", "drawing"),
    "REAL-03": ("source.jpg", "render"),
}

WEB_TYPES = {
    "lower_base": "lower_base",
    "lower_oven": "lower_base",
    "lower_drawers": "lower_base",
    "lower_sink": "lower_base",
    "upper_glass": "upper_base",
    "upper": "upper_base",
    "tall_fridge": "penal",
}
FIELDS = (
    "type", "width_mm", "height_mm", "depth_mm",
    "doors", "drawers", "shelves", "partitions",
)


def _web_module(module: dict[str, Any]) -> dict[str, Any]:
    result = dict(module)
    result["type"] = WEB_TYPES.get(str(module.get("type")), module["type"])
    facades = result.get("facades")
    if isinstance(facades, dict) and facades.get("type") == "drawers":
        facades["type"] = "none"
    allowed = {
        "type", "width", "height", "depth", "quantity", "facades",
        "drawers", "shelves", "partitions", "handle_mode", "door_system",
    }
    return {key: value for key, value in result.items() if key in allowed}


def _raw_module_values(module: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": str(module.get("class") or ""),
        "width_mm": module.get("width_mm"),
        "height_mm": module.get("height_mm"),
        "depth_mm": module.get("depth_mm"),
        "doors": len(module.get("doors") or []),
        "drawers": len(module.get("drawers") or []),
        "shelves": len(module.get("shelves") or []),
        "partitions": len(module.get("partitions") or []),
    }


def corrections(
    raw_modules: list[dict[str, Any]],
    confirmed: list[dict[str, Any]],
) -> dict[str, Any]:
    rows = []
    changed_fields = 0
    for index in range(max(len(raw_modules), len(confirmed))):
        raw = _raw_module_values(
            raw_modules[index] if index < len(raw_modules) else {}
        )
        got = (
            dict(confirmed[index]) if index < len(confirmed) else {}
        )
        expected = {
            "type": got.get("type"),
            "width_mm": got.get("width"),
            "height_mm": got.get("height"),
            "depth_mm": got.get("depth"),
            "doors": (got.get("facades") or {}).get("count"),
            "drawers": (got.get("drawers") or {}).get("count"),
            "shelves": got.get("shelves"),
            "partitions": got.get("partitions"),
        }
        changed = []
        for field in FIELDS:
            before, after = raw.get(field), expected.get(field)
            if field in {"doors", "drawers", "shelves"} and after is None:
                after = 0
            if field == "type":
                same = bool(after) and before == after
            else:
                same = before == after
            if not same:
                changed.append(field)
                changed_fields += 1
        if changed:
            rows.append({
                "module_index": index + 1,
                "before": raw,
                "after": expected,
                "changed_fields": changed,
            })
    return {
        "modules_before": len(raw_modules),
        "modules_after": len(confirmed),
        "changed_modules": len(rows),
        "changed_fields": changed_fields,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "projects", nargs="*", default=["REAL-01", "REAL-02", "REAL-03"]
    )
    args = parser.parse_args()
    client = TestClient(app)
    for project_id in args.projects:
        folder = ROOT / "data/real_projects" / project_id
        confirmed = json.loads(
            (folder / "CONFIRMED.json").read_text(encoding="utf-8")
        )
        recognition_path = (
            folder / "RECOGNITION_openai_gpt-6-luna.json"
        )
        raw = json.loads(
            recognition_path.read_text(encoding="utf-8")
        )["result"]["modules"]
        source_name, domain = SOURCE_IMAGES[project_id]
        page = folder / source_name
        with page.open("rb") as handle:
            analyze = client.post(
                "/api/analyze",
                files={"file": (page.name, handle, "image/jpeg")},
                data={"mode": "structured", "domain": domain},
            )
        analyze_data = analyze.json()
        quote_id = analyze_data.get("quote_id")
        if not quote_id:
            raise RuntimeError(
                f"{project_id}: Web не создал черновик — "
                f"{analyze_data}"
            )
        raw = (
            (analyze_data.get("structured") or {}).get("modules")
            or raw
        )
        response = client.post(
            f"/api/recalc/{quote_id}",
            json={
                "modules": [
                    _web_module(module)
                    for module in confirmed["modules"]
                ],
            },
        )
        data = response.json()
        if response.status_code != 200:
            raise RuntimeError(
                f"{project_id}: Web recalc {response.status_code}: {data}"
            )
        report = {
            "project_id": project_id,
            "analyze_quote_id": quote_id,
            "web_recalc_status": response.status_code,
            "web_recalc": data,
            "web_analyze": {
                "mode": analyze_data.get("mode"),
                "zone": analyze_data.get("zone"),
                "doors": analyze_data.get("doors"),
                "drawers": analyze_data.get("drawers"),
                "modules": len(analyze_data.get("modules") or []),
                "flags": analyze_data.get("flags"),
            },
            "corrections": corrections(raw, confirmed["modules"]),
        }
        (folder / "WEB_CONFIRM.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        sanitized = {
            "project_id": project_id,
            "analyze_quote_id": quote_id,
            "web_recalc_status": response.status_code,
            "web_totals": data.get("totals"),
            "web_doors": data.get("doors"),
            "web_drawers": data.get("drawers"),
            "web_total_width_mm": data.get("total_width_mm"),
            "web_analyze": report["web_analyze"],
            "corrections": {
                key: value for key, value in report["corrections"].items()
                if key != "rows"
            },
        }
        (folder / "WEB_CONFIRM_SUMMARY.json").write_text(
            json.dumps(sanitized, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(project_id, "ok", report["corrections"]["changed_fields"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
