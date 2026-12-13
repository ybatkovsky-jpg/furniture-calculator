"""Инвентаризация локальной библиотеки БАЗИС 2022 (только метаданные)."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(r"D:\BazisMebel")
OUT = Path("docs/bazis")
TESTED = [
    {
        "id": "tested:kitchen_sink_door_600",
        "file": "module_door.b3d",
        "type": "kitchen_lower_door",
        "size_mm": [600, 858, 600],
        "panels": 9,
        "elastic": False,
        "status": "B",
    },
    {
        "id": "tested:kitchen_drawer_600",
        "file": "module_drawer.b3d",
        "type": "kitchen_lower_drawer",
        "size_mm": [600, 858, 600],
        "panels": 13,
        "elastic": False,
        "status": "B",
    },
    {
        "id": "tested:kitchen_tall_600",
        "file": "module_tall.b3d",
        "type": "kitchen_tall",
        "size_mm": [600, 2180, 600],
        "panels": 30,
        "elastic": False,
        "status": "B",
    },
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    files = [p for p in ROOT.rglob("*") if p.is_file()]
    ext = Counter(p.suffix.lower() or "<none>" for p in files)
    bytes_by_ext: Counter[str] = Counter()
    for p in files:
        bytes_by_ext[p.suffix.lower() or "<none>"] += p.stat().st_size
    categories: dict[str, dict] = {}
    for p in files:
        rel = p.relative_to(ROOT)
        top = rel.parts[0] if len(rel.parts) > 1 else "<root>"
        item = categories.setdefault(top, {"files": 0, "bytes": 0, "extensions": Counter()})
        item["files"] += 1
        item["bytes"] += p.stat().st_size
        item["extensions"][p.suffix.lower() or "<none>"] += 1
    for item in categories.values():
        item["extensions"] = dict(item["extensions"].most_common())
    b3d_rows = []
    for p in files:
        if p.suffix.lower() != ".b3d":
            continue
        rel = p.relative_to(ROOT)
        b3d_rows.append(
            {
                "path": str(rel),
                "category": rel.parts[0] if len(rel.parts) > 1 else "<root>",
                "name": p.stem,
                "bytes": p.stat().st_size,
                "level": "B" if "2023 Модули" in str(rel) else "D",
            }
        )
    with (OUT / "B3D_INDEX.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["path", "category", "name", "bytes", "level"])
        writer.writeheader()
        writer.writerows(b3d_rows)
    libraries = []
    for p in files:
        if p.suffix.lower() not in {".blf", ".bln", ".frw", ".ldw"}:
            continue
        libraries.append(
            {
                "path": str(p.relative_to(ROOT)),
                "format": p.suffix.lower(),
                "bytes": p.stat().st_size,
                "sha256": sha256(p) if p.stat().st_size < 250_000_000 else None,
            }
        )
    tested = []
    for item in TESTED:
        path = Path(r"C:\Users\Public\BazisGateway") / item["file"]
        tested.append(
            {
                **item,
                "sha256": sha256(path) if path.exists() else None,
                "bytes": path.stat().st_size if path.exists() else None,
                "source": "локальная библиотека, копия для испытаний",
            }
        )
    catalog = {
        "version": "2026-12-13",
        "root": str(ROOT),
        "files_total": len(files),
        "bytes_total": sum(p.stat().st_size for p in files),
        "extensions": dict(ext.most_common()),
        "bytes_by_extension": dict(bytes_by_ext.most_common()),
        "categories": categories,
        "b3d_index": "B3D_INDEX.csv",
        "b3d_count": len(b3d_rows),
        "libraries": libraries,
        "tested_modules": tested,
        "levels": {
            "A": 0,
            "B": len(tested) + sum(1 for p in files if p.suffix.lower() in {".blf", ".bln"}),
            "C": sum(1 for p in files if p.suffix.lower() in {".fr3d", ".frw", ".ldw"}),
            "D": sum(1 for p in files if p.suffix.lower() in {".b3d", ".xlsx", ".dbf"}),
        },
        "note": "Содержимое библиотек не копируется; индексируются пути, размеры и хэши контейнеров.",
    }
    (OUT / "library_catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: catalog[k] for k in ("files_total", "b3d_count", "levels")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
