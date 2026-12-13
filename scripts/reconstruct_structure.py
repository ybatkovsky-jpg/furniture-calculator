"""Восстановление конструктивной структуры из bbox/масок/VLM-классов.

Не считает каждый фасад шкафом: фасады привязываются к модулям по x-перекрытию.
Используются линии столешницы/цоколя, зазоры и библиотечные ширины.
"""

from __future__ import annotations

import json
from pathlib import Path

BASE = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02\experiment")
IN = BASE / "OBJECT_CLASSIFICATION.json"
OUT = BASE / "STRUCTURE_PROPOSALS.json"
LIB_WIDTHS = [300, 400, 450, 500, 600, 700, 800, 900, 1000, 1200, 1400, 1500]


def snap_width(px: float, px_per_mm: float) -> int:
    mm = px / px_per_mm
    return min(LIB_WIDTHS, key=lambda value: abs(value - mm))


def overlap(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    return ix / max(1.0, min(a[2] - a[0], b[2] - b[0]))


def main() -> int:
    data = json.loads(IN.read_text(encoding="utf-8"))
    objects = [o for o in data["objects"] if not o.get("false_drawer")]
    # Линия столешницы: наиболее широкая горизонтальная полоса с малой высотой.
    counters = [o for o in objects if o["vlm_class"] == "countertop" and (o["box"][3] - o["box"][1]) < 80]
    counter_y = min((o["box"][1] + o["box"][3]) / 2 for o in counters) if counters else max(o["box"][3] for o in objects) * 0.75
    upper = [o for o in objects if (o["box"][1] + o["box"][3]) / 2 < counter_y]
    lower = [o for o in objects if (o["box"][1] + o["box"][3]) / 2 >= counter_y]
    # Общая ширина по столешнице; масштаб условный, только для библиотечных ширин.
    counter_width = max((o["box"][2] - o["box"][0] for o in counters), default=688)
    px_per_mm = counter_width / 2400.0

    # Шкафы сверху: cabinet bbox; фасады внутрь по x-перекрытию.
    cabinets = []
    for o in upper:
        if o["vlm_class"] != "cabinet":
            continue
        x1, _y1, x2, _y2 = o["box"]
        facades = [f for f in upper if f["vlm_class"] == "facade" and overlap(o["box"], f["box"]) > 0.3]
        cabinets.append({
            "id": f"U{len(cabinets) + 1}", "type": "upper_base", "library_width_mm": snap_width(x2 - x1, px_per_mm),
            "height_mm": 720, "depth_mm": 350, "bbox": o["box"], "facades": len(facades) or 1,
            "drawers": 0, "evidence": ["cabinet bbox", "facade by x-overlap"], "confidence": 0.62,
        })

    # Нижние модули: кластеризация по x-зазору; техника и фасады входят в модуль.
    counter_x1 = min((o["box"][0] for o in counters), default=0)
    candidates = [o for o in lower if o["vlm_class"] in {"facade", "drawer", "oven", "stove", "cabinet"} and o["box"][2] > counter_x1 + 5]
    candidates.sort(key=lambda o: o["box"][0])
    clusters: list[list[dict]] = []
    for obj in candidates:
        placed = False
        for cluster in clusters:
            c_x1 = min(c["box"][0] for c in cluster)
            c_x2 = max(c["box"][2] for c in cluster)
            span = max(c_x2, obj["box"][2]) - c_x1
            if obj["box"][0] - c_x2 <= 55 and snap_width(span, px_per_mm) <= 900:
                cluster.append(obj); placed = True; break
        if not placed:
            clusters.append([obj])
    lower_modules = []
    for index, cluster in enumerate(clusters, start=1):
        x1 = min(c["box"][0] for c in cluster); x2 = max(c["box"][2] for c in cluster)
        facades = sum(1 for c in cluster if c["vlm_class"] == "facade")
        drawers = sum(1 for c in cluster if c["vlm_class"] == "drawer")
        appliance = next((c["vlm_class"] for c in cluster if c["vlm_class"] in {"oven", "stove"}), "")
        lower_modules.append({
            "id": f"L{index}", "type": "lower_base", "library_width_mm": snap_width(x2 - x1, px_per_mm),
            "height_mm": 820, "depth_mm": 560, "bbox": [x1, min(c["box"][1] for c in cluster), x2, max(c["box"][3] for c in cluster)],
            "facades": facades, "drawers": drawers, "appliance": appliance,
            "evidence": ["countertop line", "x-gap clustering"], "confidence": 0.58,
        })

    proposal_a = {"name": "A: detected geometric grouping", "upper": cabinets, "lower": lower_modules, "confidence": 0.58}
    # Вариант B: объединить соседние нижние модули без техники.
    merged = []
    for module in lower_modules:
        if merged and not module.get("appliance") and not merged[-1].get("appliance"):
            prev = merged[-1]
            prev["id"] = prev["id"] + "+" + module["id"]
            prev["library_width_mm"] = min(1200, prev["library_width_mm"] + module["library_width_mm"])
            prev["facades"] += module["facades"]; prev["drawers"] += module["drawers"]
            prev["bbox"][2] = module["bbox"][2]; prev["confidence"] = 0.45
        else:
            merged.append(dict(module, bbox=list(module["bbox"])))
    proposal_b = {"name": "B: merge adjacent lower bases", "upper": cabinets, "lower": merged, "confidence": 0.45}
    payload = {
        "source": str(IN), "countertop_y": round(counter_y, 1), "counter_width_px": counter_width,
        "assumed_total_width_mm": 2400, "absolute_scale_confirmed": False,
        "proposals": [proposal_a, proposal_b],
        "notes": ["bbox/маски — реальные; абсолютный масштаб не подтверждён",
                  "ширины округлены до библиотечных; высоты/глубины — типовые допущения",
                  "фасады не считаются самостоятельными шкафами"],
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"upper": len(cabinets), "lower": len(lower_modules), "proposals": len(payload["proposals"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
