"""Параметрическая BOM: панели из модели + правила кромки/фурнитуры."""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path("docs/bazis/parametric")


def edges_for(panels: list[dict], doors: int) -> list[dict]:
    rows = []
    carcass = panels[:-doors - 1] if doors else panels[:-1]
    back = panels[-doors - 1] if doors else panels[-1]
    facades = panels[-doors:] if doors else []
    for index, panel in enumerate(carcass):
        w = float(panel["w"])
        h = float(panel["h"])
        length = h if index < 2 else w
        rows.append({"kind": "EDGE", "name": "K04x19", "qty": 1, "unit": "м",
                     "length_mm": length, "rule": "передняя кромка корпуса"})
    for panel in facades:
        w = float(panel["w"])
        h = float(panel["h"])
        rows.append({"kind": "EDGE", "name": "K04x19", "qty": 1, "unit": "м",
                     "length_mm": 2 * (w + h), "rule": "периметр фасада"})
    _ = back
    return rows


def main() -> int:
    summary = []
    for path in sorted(ROOT.glob("*.json")):
        if path.name.endswith("_BOM.json"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        panels = data.get("panels") or []
        params = data.get("parameters") or {}
        doors = int(params.get("doors") or 0)
        shelves = int(params.get("shelves") or 0)
        rows = []
        for index, panel in enumerate(panels):
            rows.append({"kind": "PANEL", "name": f"panel_{index + 1}", "qty": 1,
                         "unit": "шт", "length_mm": panel.get("w"),
                         "width_mm": panel.get("h"), "thickness_mm": panel.get("t"),
                         "material": panel.get("material"), "rule": "геометрия"})
        rows.extend(edges_for(panels, doors))
        rows.extend([
            {"kind": "HARDWARE", "name": "Петля", "qty": 2 * doors, "unit": "шт", "rule": "2 на фасад"},
            {"kind": "HARDWARE", "name": "Ручка", "qty": doors, "unit": "шт", "rule": "1 на фасад"},
            {"kind": "HARDWARE", "name": "Полкодержатель", "qty": 4 * shelves, "unit": "шт", "rule": "4 на полку"},
            {"kind": "HARDWARE", "name": "Конфирмат", "qty": 8 + 4 * shelves, "unit": "шт", "rule": "предварительно"},
        ])
        stem = path.stem
        (ROOT / f"{stem}_BOM.json").write_text(
            json.dumps({"parameters": params, "rows": rows, "rules": "предварительные"},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        with (ROOT / f"{stem}_BOM.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        edge_m = sum(float(row["length_mm"] or 0) for row in rows if row["kind"] == "EDGE") / 1000
        summary.append({"name": stem, "panels": len(panels), "doors": doors, "shelves": shelves,
                        "edge_m": round(edge_m, 2), "hinges": 2 * doors,
                        "handles": doors, "shelf_supports": 4 * shelves})
    (ROOT / "BOM_SUMMARY.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
