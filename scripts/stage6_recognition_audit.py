"""P0-04: аудит распознавания на сохранённых наблюдениях (без VLM).

Запуск:
    python scripts/stage6_recognition_audit.py

Читает только JSON-наблюдения из tests/fixtures/recognition: исходный
шестимодульный лист и пять сохранённых независимых примеров. Сравнивает
корпуса, двери, ящики, координаты, размеры и потери на этапах.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_replay import reprocess_observation  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "recognition"
OUTPUT = ROOT / "docs" / "sales_rules" / "RECOGNITION_STAGE6_AUDIT_2026-12-16.json"

# Геометрия листа E2E-03 из исходного SVG (578×447), включая цоколь.
E2E_SVG = (578.0, 447.0)
E2E_GROUND_TRUTH = [
    {"id": "M1", "x": 24.0, "w": 73.5, "y": 265.25, "h": 86.1,
     "width_mm": 700, "height_mm": 820, "doors": 2, "drawers": 0},
    {"id": "M2", "x": 106.95, "w": 63.0, "y": 265.25, "h": 86.1,
     "width_mm": 600, "height_mm": 820, "doors": 0, "drawers": 4},
    {"id": "M3", "x": 179.4, "w": 105.0, "y": 265.25, "h": 86.1,
     "width_mm": 1000, "height_mm": 820, "doors": 2, "drawers": 0},
    {"id": "M4", "x": 293.85, "w": 73.5, "y": 275.75, "h": 75.6,
     "width_mm": 700, "height_mm": 720, "doors": 2, "drawers": 0,
     "glass": True},
    {"id": "M5", "x": 376.8, "w": 94.5, "y": 275.75, "h": 75.6,
     "width_mm": 900, "height_mm": 720, "doors": 2, "drawers": 0,
     "glass": True},
    {"id": "M6", "x": 480.75, "w": 73.5, "y": 92.0, "h": 259.35,
     "width_mm": 700, "height_mm": 2470, "doors": 1, "drawers": 0},
]


def _pct(value: float, total: float) -> float:
    return round(value / total * 100.0, 3)


def _door_like(raw: dict[str, Any]) -> int:
    return sum(
        1 for item in (raw.get("facades") or [])
        if isinstance(item, dict)
        and str(item.get("kind") or "door").lower() in {"door", "glass"}
    )


def _drawers_raw(raw: dict[str, Any]) -> int:
    total = 0
    indices = set(raw.get("drawer_indices") or [])
    counts = raw.get("drawer_counts") or {}
    for index, item in enumerate(raw.get("facades") or [], start=1):
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "door").lower()
        if kind == "drawer" or index in indices:
            try:
                total += max(1, int(counts.get(str(index), counts.get(index, 1))))
            except (TypeError, ValueError):
                total += 1
    return total


def _audit_one(
    identifier: str,
    raw: dict[str, Any],
    *,
    labels: dict[str, Any],
    dimensions: dict[str, float],
    ground_truth: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    unscaled = reprocess_observation(raw)
    scaled = reprocess_observation(raw, **dimensions)
    accounting = unscaled["observation_accounting"]
    modules = scaled.get("modules") or []
    objects = unscaled.get("objects") or []
    doors_detected = sum(int(obj["door_count"]) for obj in objects)
    drawers_detected = sum(int(obj["drawer_count"]) for obj in objects)
    row: dict[str, Any] = {
        "id": identifier,
        "labels": labels,
        "dimensions_input": dimensions,
        "stages": {
            "raw_observations": accounting["raw_facades"],
            "parsed_observations": accounting["parsed_observations"],
            "explicit_carcasses": accounting["explicit_carcasses"],
            "unparsed": accounting["unparsed"],
            "grouped_into_carcasses": accounting["carcasses"],
            "children": accounting["grouped_observations"],
            "lost_after_grouping": accounting["lost_after_grouping"],
            "unaccounted": accounting["unaccounted"],
        },
        "counts": {
            "carcasses": len(objects),
            "doors_model_raw": _door_like(raw),
            "doors_detected": doors_detected,
            "doors_label": labels.get("doors"),
            "doors_delta": (
                doors_detected - int(labels["doors"])
                if labels.get("doors") is not None else None
            ),
            "drawers_model_raw": _drawers_raw(raw),
            "drawers_detected": drawers_detected,
            "drawers_label": labels.get("drawers"),
            "glass_objects": sum(1 for obj in objects if obj.get("glass_count")),
        },
        "objects": [
            {
                "id": obj.get("id"),
                "type": obj.get("type"),
                "zone": obj.get("zone"),
                "bbox_pct": obj.get("bbox_pct"),
                "doors": obj.get("door_count"),
                "drawers": obj.get("drawer_count"),
                "niches": obj.get("niche_count"),
                "appliances": obj.get("appliance_count"),
                "children": [child.get("kind") for child in obj.get("children") or []],
            }
            for obj in objects
        ],
        "modules_mm": [
            {
                "type": module.get("type"),
                "width_mm": module.get("width"),
                "height_mm": module.get("height"),
                "depth_mm": module.get("depth"),
                "doors": (module.get("facades") or {}).get("count"),
                "drawers": (module.get("drawers") or {}).get("count"),
                "bbox_pct": module.get("bbox"),
            }
            for module in modules
        ],
        "scale": scaled.get("scaling") or {},
        "unresolved": scaled.get("unresolved") or [],
        "warnings": scaled.get("warnings") or [],
        "boundary_merges": len(scaled.get("boundary_merges") or []),
    }
    if ground_truth:
        width_total, height_total = E2E_SVG
        comparisons = []
        for position, (expected, detected) in enumerate(
            zip(ground_truth, objects, strict=False)
        ):
            bbox = detected.get("bbox_pct") or {}
            expected_x = _pct(expected["x"], width_total)
            expected_w = _pct(expected["w"], width_total)
            expected_y = _pct(expected["y"], height_total)
            expected_h = _pct(expected["h"], height_total)
            comparisons.append({
                "id": expected["id"],
                "expected_bbox_pct": {
                    "x": expected_x, "w": expected_w,
                    "y": expected_y, "h": expected_h,
                },
                "detected_bbox_pct": bbox,
                "delta_pct": {
                    "x": round(float(bbox.get("x") or 0) - expected_x, 3),
                    "w": round(float(bbox.get("w") or 0) - expected_w, 3),
                    "y": (
                        round(float(bbox["y"]) - expected_y, 3)
                        if bbox.get("y") is not None else None
                    ),
                    "h": (
                        round(float(bbox["h"]) - expected_h, 3)
                        if bbox.get("h") is not None else None
                    ),
                },
                "expected_width_mm": expected["width_mm"],
                "detected_width_mm": (
                    modules[position].get("width")
                    if position < len(modules) else None
                ),
                "expected_height_mm": expected["height_mm"],
                "detected_height_mm": (
                    modules[position].get("height")
                    if position < len(modules) else None
                ),
                "expected_doors": expected["doors"],
                "detected_doors": detected.get("door_count"),
                "expected_drawers": expected["drawers"],
                "detected_drawers": detected.get("drawer_count"),
            })
        row["ground_truth_comparison"] = comparisons
    return row


def main() -> dict[str, Any]:
    e2e_raw = json.loads(
        (FIXTURES / "e2e03_observation.json").read_text(encoding="utf-8")
    )
    e2e = _audit_one(
        "e2e-03",
        e2e_raw,
        labels={"width_mm": 4600, "doors": 9, "drawers": 4, "carcasses": 6},
        dimensions={"width_mm": 4600, "height_mm": 2470, "depth_mm": 600},
        ground_truth=E2E_GROUND_TRUTH,
    )
    saved = json.loads(
        (FIXTURES / "saved_examples.json").read_text(encoding="utf-8")
    )
    examples = []
    for item in saved["examples"]:
        labels = item.get("labels") or {}
        width = labels.get("width_mm")
        examples.append(_audit_one(
            item["id"],
            item["raw_observation"],
            labels=labels,
            dimensions={
                "width_mm": float(width or 1000),
                # Высота/глубина в независимых метках не подтверждены;
                # для сверки ширин используем явно помеченные стандарты.
                "height_mm": 2500.0,
                "depth_mm": 560.0,
            },
        ))
    result = {
        "date": "2026-12-16",
        "method": "reprocess_observation по сохранённым наблюдениям, без вызовов VLM",
        "note": (
            "Для пяти примеров альбома независимых меток координат и полного "
            "состава корпусов нет: локализация подтверждена только для E2E-03 "
            "по исходному SVG. Высоты/глубины примеров — стандартные допущения "
            "для сверки ширин, а не подтверждённые размеры."
        ),
        "e2e_03": e2e,
        "saved_examples": examples,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    data = main()
    print("P0-04 audit written:", OUTPUT)
    for item in [data["e2e_03"], *data["saved_examples"]]:
        print(
            item["id"],
            "carcasses", item["counts"]["carcasses"],
            "doors", item["counts"]["doors_detected"],
            "/", item["counts"]["doors_label"],
            "drawers", item["counts"]["drawers_detected"],
            "raw", item["stages"]["raw_observations"],
            "lost", item["stages"]["lost_after_grouping"],
        )
