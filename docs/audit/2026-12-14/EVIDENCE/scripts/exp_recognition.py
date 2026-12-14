"""Метрики распознавания по кэшу: альбом Рокоссовского-59-79 (12 стр.)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

ALBUM = ROOT / "input_images"
CACHE = ROOT / "data" / "recognition_cache"

TRUTH = {
    "0001": {"width": 1650, "doors": 2, "zone": "Прихожая"},
    "0002": {"width": 4860, "doors": 15, "zone": "Кухня"},
    "0004": {"width": 1830, "doors": None, "zone": "Гостиная"},
    "0008": {"width": 2200, "doors": 0, "zone": "Детская"},
    "0011": {"width": 1581, "doors": 3, "zone": "Ванная"},
}


def door_count(modules):
    total = 0
    for m in modules:
        f = m.get("facades")
        if isinstance(f, dict):
            total += int(f.get("count") or 0)
        elif isinstance(f, list):
            total += len(f)
        total += int(m.get("facade_count") or 0)
    return total


def drawer_count(modules):
    total = 0
    for m in modules:
        d = m.get("drawers")
        if isinstance(d, dict):
            total += int(d.get("count") or 0)
        elif isinstance(d, list):
            total += len(d)
        total += int(m.get("drawer_count") or 0)
    return total


print("page | cache files | zone | width_obs/truth | doors_obs/truth | modules | drawers | conf")
rows = []
for page in [f"{i:04d}" for i in range(1, 13)]:
    image = next(ALBUM.glob(f"*page-{page}.jpg"), None)
    if image is None:
        continue
    key = hashlib.sha256(image.read_bytes()).hexdigest()[:16]
    files = sorted(CACHE.glob(f"{key}_*.json"))
    if not files:
        print(f"{page} | нет кэша")
        continue
    best = None
    for f in files:
        try:
            payload = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        data = payload.get("data") or {}
        if data.get("modules") is not None:
            best = (f, payload, data)
    if best is None:
        print(f"{page} | кэш без data.modules")
        continue
    f, payload, data = best
    mods = data.get("modules") or []
    width = int(data.get("total_width_mm") or 0)
    doors = door_count(mods)
    drawers = drawer_count(mods)
    truth = TRUTH.get(page, {})
    tw = truth.get("width")
    td = truth.get("doors")
    rows.append({
        "page": page, "file": f.name, "zone": data.get("zone_type"),
        "width": width, "truth_width": tw,
        "width_err_pct": round((width - tw) / tw * 100, 1) if tw else None,
        "doors": doors, "truth_doors": td, "door_err": (doors - td) if td is not None else None,
        "modules": len(mods), "drawers": drawers,
        "confidence": data.get("confidence"), "approved": payload.get("approved"),
        "attempts": payload.get("attempts"),
    })
    print(f"{page} | {len(files)} | {data.get('zone_type')} | {width}/{tw} | {doors}/{td} | "
          f"{len(mods)} | {drawers} | {data.get('confidence')}")

print()
print("=== сводка по 5 эталонным точкам ===")
checked = [r for r in rows if r["truth_width"]]
width_ok = [r for r in checked if r["width_err_pct"] is not None and abs(r["width_err_pct"]) <= 10]
door_rows = [r for r in checked if r["truth_doors"] is not None]
door_ok = [r for r in door_rows if r["door_err"] == 0]
print(f"габарит в ±10%: {len(width_ok)}/{len(checked)}")
print(f"двери точно: {len(door_ok)}/{len(door_rows)}")
print(f"все страницы: {len(rows)}; модулей всего: {sum(r['modules'] for r in rows)}; "
      f"дверей всего: {sum(r['doors'] for r in rows)}")

Path(ROOT / "_audit_work/2026-12-14/recognition_metrics.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
)
