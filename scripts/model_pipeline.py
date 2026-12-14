"""Предварительный конвейер: все объекты модели -> спецификация/раскрой/цена."""

from __future__ import annotations

import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part
from app.services.cost_calc import calculate_cost

MODEL = Path(os.environ.get("MODEL_PATH", str(ROOT / "temp" / "confirmed_kitchen.json")))
OUT = Path(os.environ.get("MODEL_OUTPUT_DIR", r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02"))
JOB_ID = os.environ.get("MODEL_JOB_ID", "")
MODEL_FILE = os.environ.get("MODEL_FILE", "confirmed_kitchen.b3d")


def classify(material: str, name: str = "") -> str:
    low = material.casefold()
    n = name.casefold()
    if "лдсп" in low or "ldsp" in low:
        return "LDSP"
    if "лдвп" in low or "хдф" in low or "hdf" in low:
        return "HDF"
    if "цоколь" in n:
        return "PLINTH"
    if "фасад" in low:
        return "FACADE"
    if "короб" in low or "мдф" in low or "mdf" in low:
        return "MDF"
    if "столешниц" in low:
        return "COUNTERTOP"
    if "хром" in low or "чёрн" in low or "черн" in low:
        return "PROFILE"
    return "OTHER"


def main() -> int:
    data = json.loads(MODEL.read_text(encoding="utf-8-sig"))
    all_items = []
    for index, panel in enumerate(data.get("panels") or [], start=1):
        w = round(float(panel.get("w") or 0))
        h = round(float(panel.get("h") or 0))
        t = float(panel.get("t") or 0)
        kind = classify(str(panel.get("material") or ""), str(panel.get("name") or ""))
        all_items.append({
            "id": index,
            "name": panel.get("name") or f"p{index}",
            "w": w,
            "h": h,
            "t": t,
            "material": panel.get("material") or "",
            "kind": kind,
            "sheet_kind": kind if kind in {"LDSP", "HDF", "MDF"} else "",
        })

    if not all_items:
        raise ValueError("empty model: no panels")
    OUT.mkdir(parents=True, exist_ok=True)

    parts = [
        Part(
            id=str(item["id"]),
            module_id="prelim",
            name=item["name"],
            material={"LDSP": "ЛДСП", "HDF": "ХДФ", "MDF": "МДФ"}[item["kind"]],
            width_mm=item["w"],
            height_mm=item["h"],
            thickness_mm=item["t"],
        )
        for item in all_items
        if item["kind"] in {"LDSP", "HDF", "MDF"}
    ]
    nest = nest_parts_guillotine(parts, grain_locked=False)
    counts = Counter(item["kind"] for item in all_items)
    sheets = Counter(layout.material for layout in nest.layouts)
    material_cost = sheets.get("ЛДСП", 0) * 6650 + sheets.get("ХДФ", 0) * 1500
    edge_m = float(os.environ.get("EDGE_M", "0")) or sum((x["w"] + 2 * x["h"]) / 1000 for x in all_items if x["kind"] == "LDSP")
    facade_area = sum(x["w"] * x["h"] for x in all_items if x["kind"] == "FACADE") / 1_000_000
    plinth_area = sum(x["w"] * x["h"] for x in all_items if x["kind"] == "PLINTH") / 1_000_000
    counter_area = sum(x["w"] * x["h"] for x in all_items if x["kind"] == "COUNTERTOP") / 1_000_000
    cost = calculate_cost(
        material_cost=material_cost,
        edge_cost=edge_m * 34,
        facade_cost=facade_area * 9700 + plinth_area * 9700,
        countertop_cost=counter_area * 2834,
        hardware_cost=0,
    )
    with (OUT / "MODEL_SPEC.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(all_items[0]))
        writer.writeheader()
        writer.writerows(all_items)
    payload = {
        "model": str(MODEL),
        "model_file": MODEL_FILE,
        "job_id": JOB_ID,
        "objects": len(all_items),
        "included_in_sheet_nesting": len(parts),
        "by_kind": dict(counts),
        "sheets": nest.sheets_count,
        "by_sheet_material": dict(sheets),
        "used_area_m2": nest.used_area_m2,
        "waste_percent": nest.waste_percent,
        "unplaced": nest.unplaced,
        "edge_m": round(edge_m, 2),
        "facade_m2": round(facade_area, 3),
        "plinth_m2": round(plinth_area, 3),
        "countertop_m2": round(counter_area, 3),
        "cost_default_30": cost.final_cash,
        "note": "Все объекты распределены; фурнитура модели не задана; стоимость неполная",
    }
    (OUT / "MODEL_COST.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
