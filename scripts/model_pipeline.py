"""Предварительный конвейер: собранная модель -> спецификация/раскрой/цена."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part
from app.services.cost_calc import calculate_cost

MODEL = ROOT / "temp" / "preliminary_kitchen.json"
OUT = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02")


def main() -> int:
    data = json.loads(MODEL.read_text(encoding="utf-8-sig"))
    items = []
    for index, panel in enumerate(data.get("panels") or [], start=1):
        mat = str(panel.get("material") or "")
        low = mat.casefold()
        if "лдсп" in low or "ldsp" in low:
            kind = "LDSP"
        elif "хдф" in low or "hdf" in low:
            kind = "HDF"
        elif "мдф" in low or "mdf" in low:
            kind = "MDF"
        else:
            continue
        w = round(float(panel.get("w") or 0))
        h = round(float(panel.get("h") or 0))
        t = float(panel.get("t") or 0)
        if w <= 0 or h <= 0:
            continue
        items.append({"name": panel.get("name") or f"p{index}", "w": w, "h": h, "t": t, "kind": kind})
    parts = [Part(id=str(i), module_id="prelim", name=x["name"], material={"LDSP": "ЛДСП", "HDF": "ХДФ", "MDF": "МДФ"}[x["kind"]], width_mm=x["w"], height_mm=x["h"], thickness_mm=x["t"]) for i, x in enumerate(items, 1)]
    nest = nest_parts_guillotine(parts, grain_locked=False)
    counts = Counter(x["kind"] for x in items)
    sheets = Counter(layout.material for layout in nest.layouts)
    material_cost = sheets.get("ЛДСП", 0) * 6650 + sheets.get("ХДФ", 0) * 1500
    edge_m = sum((x["w"] + 2 * x["h"]) / 1000 for x in items if x["kind"] == "LDSP")
    cost = calculate_cost(material_cost=material_cost, edge_cost=edge_m * 34, facade_cost=0)
    with (OUT / "MODEL_SPEC.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["name", "w", "h", "t", "kind"])
        writer.writeheader()
        writer.writerows(items)
    payload = {
        "model": str(MODEL),
        "panels": len(items),
        "by_kind": dict(counts),
        "sheets": nest.sheets_count,
        "by_sheet_material": dict(sheets),
        "used_area_m2": nest.used_area_m2,
        "waste_percent": nest.waste_percent,
        "unplaced": nest.unplaced,
        "edge_m": round(edge_m, 2),
        "cost_default_30": cost.final_cash,
        "note": "Предварительная модель 5 модулей; фурнитура/фасады не включены, стоимость неполная",
    }
    (OUT / "MODEL_COST.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
