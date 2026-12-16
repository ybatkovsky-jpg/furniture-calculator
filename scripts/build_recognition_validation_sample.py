"""Собрать независимую проверочную выборку с размеченными границами.

Метки строятся из геометрии панелей B3D-деревьев и того же преобразования
координат, которым нарисован SVG-фронт заказа. Ответы VLM, кэш и
подтверждённые JSON распознавания в разметке не используются.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_library_visual import (  # noqa: E402
    _GAP,
    _SCALE,
    _panel_kind,
)

SAMPLES = [
    ("E2E-01", "docs/bazis/working_library/orders/E2E-01"),
    ("E2E-02", "docs/bazis/working_library/orders/E2E-02"),
    ("REAL-01", "docs/bazis/working_library/orders/REAL-01"),
    ("REAL-02", "docs/bazis/working_library/orders/REAL-02"),
    ("REAL-03", "docs/bazis/working_library/orders/REAL-03"),
]
OUTPUT = ROOT / "tests" / "fixtures" / "recognition" / "validation_sample.json"


def _front_kind(panel: dict[str, Any]) -> str:
    name = str(panel.get("name") or "").casefold()
    material = str(panel.get("material") or "").casefold()
    if "цокол" in name:
        return "plinth"
    if "полка" in name:
        return "shelf"
    if "ящик" in name:
        return "drawer"
    if "дверь" in name or "витрина" in name:
        return "door"
    if "стекл" in material or "gls/" in material or "стекло" in name:
        return "glass"
    if _panel_kind(panel) == "facade":
        return "door"
    return "panel"


def _build_one(sample_id: str, folder: str) -> dict[str, Any]:
    base = ROOT / folder
    tree_path = base / f"{sample_id}_TREE.json"
    svg_path = base / f"{sample_id}_VISUAL.svg"
    trees = json.loads(tree_path.read_text(encoding="utf-8"))
    svg_text = svg_path.read_text(encoding="utf-8")
    match = re.search(
        r'<svg[^>]*width="([\d.]+)"[^>]*height="([\d.]+)"', svg_text
    )
    if not match:
        raise ValueError(f"{sample_id}: не найдены размеры SVG")
    svg_w, svg_h = float(match.group(1)), float(match.group(2))

    modules = []
    cursor = 0.0
    max_height = 0.0
    for module_id, tree in trees.items():
        panels = [
            panel for panel in (tree.get("panels") or [])
            if panel.get("bounds") and panel.get("w") and panel.get("h")
        ]
        if not panels:
            continue
        x_min = min(panel["bounds"]["min"][0] for panel in panels)
        y_min = min(panel["bounds"]["min"][1] for panel in panels)
        y_max = max(panel["bounds"]["max"][1] for panel in panels)
        width = max(
            panel["bounds"]["max"][0] for panel in panels
        ) - x_min
        height = y_max - y_min
        modules.append({
            "id": module_id, "panels": panels,
            "x_min": x_min, "y_min": y_min,
            "x": cursor, "width": width, "height": height,
        })
        cursor += width + _GAP
        max_height = max(max_height, height)
    drawing_height = max_height * _SCALE
    header = 92.0
    margin = 24.0
    baseline = header + drawing_height

    objects = []
    fronts = []
    for module in modules:
        x_off = margin + module["x"] * _SCALE
        left = x_off
        right = x_off + module["width"] * _SCALE
        top = baseline - module["height"] * _SCALE
        bottom = baseline
        objects.append({
            "id": module["id"],
            "bbox_px": {
                "x": round(left, 2), "y": round(top, 2),
                "w": round(right - left, 2), "h": round(bottom - top, 2),
            },
            "bbox_pct": {
                "x": round(left / svg_w * 100, 3),
                "y": round(top / svg_h * 100, 3),
                "w": round((right - left) / svg_w * 100, 3),
                "h": round((bottom - top) / svg_h * 100, 3),
            },
            "width_mm": round(module["width"], 1),
            "height_mm": round(module["height"], 1),
        })
        for panel_index, panel in enumerate(module["panels"], start=1):
            kind = _front_kind(panel)
            if kind in {"plinth", "shelf", "panel"}:
                continue
            bounds = panel["bounds"]
            fx = x_off + (bounds["min"][0] - module["x_min"]) * _SCALE
            fy = baseline - (bounds["max"][1] - module["y_min"]) * _SCALE
            fw = (bounds["max"][0] - bounds["min"][0]) * _SCALE
            fh = (bounds["max"][1] - bounds["min"][1]) * _SCALE
            if fw <= 0.15 or fh <= 0.15:
                continue
            fronts.append({
                "id": f"{module['id']}_f{panel_index}",
                "module_id": module["id"],
                "kind": kind,
                "bbox_px": {
                    "x": round(fx, 2), "y": round(fy, 2),
                    "w": round(fw, 2), "h": round(fh, 2),
                },
                "bbox_pct": {
                    "x": round(fx / svg_w * 100, 3),
                    "y": round(fy / svg_h * 100, 3),
                    "w": round(fw / svg_w * 100, 3),
                    "h": round(fh / svg_h * 100, 3),
                },
            })
    return {
        "id": sample_id,
        "source_svg": str(svg_path.relative_to(ROOT)),
        "source_tree": str(tree_path.relative_to(ROOT)),
        "image_size_svg": [svg_w, svg_h],
        "labels_source": "B3D panel bounds + render_order_svg geometry",
        "objects": objects,
        "fronts": fronts,
        "counts": {
            "carcasses": len(objects),
            "doors": sum(1 for item in fronts if item["kind"] == "door"),
            "drawers": sum(1 for item in fronts if item["kind"] == "drawer"),
            "glass": sum(1 for item in fronts if item["kind"] == "glass"),
        },
    }


def main() -> int:
    samples = [_build_one(sample_id, folder) for sample_id, folder in SAMPLES]
    payload = {
        "version": "2026-12-16",
        "description": (
            "Независимая проверочная выборка: 5 фронтальных листов, границы "
            "корпусов и фасадов размечены по геометрии B3D-панелей. "
            "E2E-03 в выборку не входит (он использован для эксперимента)."
        ),
        "samples": samples,
    }
    OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("validation sample:", OUTPUT)
    for sample in samples:
        print(
            sample["id"], sample["counts"],
            "objects", len(sample["objects"]), "fronts", len(sample["fronts"]),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
