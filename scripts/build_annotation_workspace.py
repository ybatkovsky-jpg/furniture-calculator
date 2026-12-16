"""Создать задачи bbox-разметки и зафиксировать train/val/test split."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = (
    ROOT / "docs/bazis/recognition/benchmark"
    / "BENCHMARK_30_2026-12-15.json"
)
OUT_DIR = ROOT / "docs/bazis/recognition/annotations"
TASKS = OUT_DIR / "TASKS_2026-12-16.json"
SPLIT = OUT_DIR / "DATASET_SPLIT_2026-12-16.json"

REAL_SPLIT = {
    "album-page-0001": "train",
    "album-page-0002": "val",
    "album-page-0003": "train",
    "album-page-0004": "val",
    "album-page-0005": "train",
    "album-page-0006": "train",
    "album-page-0007": "val",
    "album-page-0008": "train",
    "album-page-0010": "train",
    "album-page-0011": "val",
    "album-page-0009": "test",
    "album-page-0012": "test",
}
SCOPE_REGIONS = {
    "album-page-0001": [1207, 535, 653, 866],
    "album-page-0004": [1685, 965, 865, 155],
    "album-page-0006": [1170, 1355, 1945, 125],
    "album-page-0012": [1182, 485, 373, 1175],
    "album-page-0009": [1223, 1515, 205, 835],
}


def main() -> int:
    manifest = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    items = list(manifest["items"])
    by_id = {item["id"]: item for item in items}
    tasks = []
    split = {
        "version": "2026-12-16",
        "note": (
            "Контрольные B3D-листы уже использовались в сравнительных "
            "испытаниях: это train/val, не независимый test. "
            "Независимый test — ранее не размеченные реальные листы "
            "0009 и 0012; их bbox-разметка ведётся в Web-интерфейсе."
        ),
        "items": [],
    }
    for item in items:
        split["items"].append({
            "id": item["id"],
            "kind": item["kind"],
            "split": (
                REAL_SPLIT.get(item["id"], "val")
                if item["kind"] == "real_page"
                else (
                    "train" if int(item["id"].split("-")[1]) <= 14
                    else "val"
                )
            ),
            "label_status": item.get("label_status"),
        })
        if item["kind"] == "real_page":
            tasks.append({
                "id": item["id"],
                "image": item["image"],
                "title": f"Реальный лист {item['id']}",
                "split": REAL_SPLIT.get(item["id"], "val"),
                "kind": "real_page_bbox",
                "scope": "front_elevation",
                "classes": ["module", "door", "drawer"],
                "scope_bbox_px": SCOPE_REGIONS.get(item["id"]),
            })
    for page_id in ("album-page-0009", "album-page-0012"):
        if page_id in by_id:
            continue
        image = (
            "input_images/"
            "Альбом чертежей Рокоссовского-59-79_"
            f"page-{page_id.rsplit('-', 1)[-1]}.jpg"
        )
        split["items"].append({
            "id": page_id,
            "kind": "real_page",
            "split": "test",
            "label_status": "unlabeled_held_out",
        })
        tasks.append({
            "id": page_id,
            "image": image,
            "title": f"Независимый тестовый лист {page_id}",
            "split": "test",
            "kind": "real_page_bbox",
            "scope": "front_elevation",
            "classes": ["module", "door", "drawer"],
            "scope_bbox_px": SCOPE_REGIONS.get(page_id),
        })
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TASKS.write_text(
        json.dumps({"tasks": tasks}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    SPLIT.write_text(
        json.dumps(split, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"tasks={len(tasks)} split_items={len(split['items'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
