"""Подготовить единый файл разметки оригинальных листов дизайнеров.

Источник — сохранённые Web-разметки `docs/bazis/recognition/annotations/real`
для пяти оригинальных листов альбома (не SVG из B3D). Изображения остаются
исходными `input_images/...`; координаты переводятся из пикселей в проценты.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ANNOTATIONS = ROOT / "docs" / "bazis" / "recognition" / "annotations" / "real"
OUTPUT = ROOT / "tests" / "fixtures" / "recognition" / "original_bbox_markup.json"
IMAGE_SIZE = (4961, 3508)


def _pct(bbox: list[float], width: int, height: int) -> dict[str, float]:
    x, y, w, h = (float(value) for value in bbox)
    return {
        "x": round(x / width * 100, 3),
        "y": round(y / height * 100, 3),
        "w": round(w / width * 100, 3),
        "h": round(h / height * 100, 3),
    }


def _inside(child: dict[str, float], parent: dict[str, float], tolerance: float = 1.0) -> bool:
    return (
        child["x"] >= parent["x"] - tolerance
        and child["y"] >= parent["y"] - tolerance
        and child["x"] + child["w"] <= parent["x"] + parent["w"] + tolerance
        and child["y"] + child["h"] <= parent["y"] + parent["h"] + tolerance
    )


def build() -> dict[str, Any]:
    samples = []
    issues = []
    for path in sorted(ANNOTATIONS.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        labels = payload.get("labels") or []
        if not labels:
            continue
        width, height = IMAGE_SIZE
        objects = []
        modules = []
        for item in labels:
            bbox_px = [float(value) for value in item.get("bbox") or []]
            if len(bbox_px) != 4 or bbox_px[2] <= 0 or bbox_px[3] <= 0:
                issues.append(f"{path.name}: некорректный bbox")
                continue
            kind = str(item.get("class") or "")
            box_pct = _pct(bbox_px, width, height)
            row = {
                "id": f"{payload.get('task_id')}_{len(objects) + 1}",
                "class": kind,
                "bbox_px": bbox_px,
                "bbox_pct": box_pct,
                "disputed": bool(item.get("disputed")),
            }
            objects.append(row)
            if kind == "module":
                modules.append(row)
        if not modules:
            issues.append(f"{path.name}: нет ни одного module")
        for item in objects:
            if item["class"] == "module":
                continue
            parent = next(
                (module for module in modules
                 if _inside(item["bbox_pct"], module["bbox_pct"])),
                None,
            )
            if parent is None:
                issues.append(
                    f"{path.name}: {item['class']} вне module"
                )
            else:
                item["module_id"] = parent["id"]
        evaluation_region = None
        if modules:
            left = min(module["bbox_pct"]["x"] for module in modules)
            top = min(module["bbox_pct"]["y"] for module in modules)
            right = max(
                module["bbox_pct"]["x"] + module["bbox_pct"]["w"]
                for module in modules
            )
            bottom = max(
                module["bbox_pct"]["y"] + module["bbox_pct"]["h"]
                for module in modules
            )
            evaluation_region = {
                "x": round(left, 3), "y": round(top, 3),
                "w": round(right - left, 3), "h": round(bottom - top, 3),
            }
        image = str(payload.get("image") or "").replace("\\", "/")
        samples.append({
            "id": payload.get("task_id"),
            "image": image,
            "split": payload.get("split"),
            "scope": payload.get("scope"),
            "annotator": payload.get("annotator") or "web_annotation",
            "annotated_at": payload.get("updated_at") or "",
            "image_size": [width, height],
            "labels_source": "ручная Web-разметка оригинала дизайнера",
            "evaluation_region": evaluation_region,
            "objects": objects,
            "counts": {
                "modules": sum(1 for item in objects if item["class"] == "module"),
                "doors": sum(1 for item in objects if item["class"] == "door"),
                "drawers": sum(1 for item in objects if item["class"] == "drawer"),
            },
        })
    return {
        "version": "2026-12-17",
        "description": (
            "Разметка пяти оригинальных листов альбома дизайнера: исходные "
            "изображения input_images (не SVG из B3D), координаты в пикселях "
            "и процентах. Оценивается область размеченных module; "
            "неразмеченные части листа не считаются объектами эталона."
        ),
        "issues": issues,
        "samples": samples,
    }


def main() -> int:
    payload = build()
    OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("samples:", len(payload["samples"]), "issues:", payload["issues"])
    for sample in payload["samples"]:
        print(sample["id"], sample["counts"])
    print("output:", OUTPUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
