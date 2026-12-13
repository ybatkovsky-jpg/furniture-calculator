"""Аудит экономики REAL-KITCHEN-02: доказательные количества и допущения."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

ROOT = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02")
PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part
from app.services.cost_calc import calculate_cost

SHEETS = {"LDS P": (2800, 2070), "HDF": (2800, 2070), "MDF": (2800, 1220)}
SHEET_PRICE = {"LDS P": 6650.0, "HDF": 1500.0}
EDGE_PRICE = {0.4: 17.5, 0.8: 34.0}


def kind(name: str, material: str, thickness: float | None = None) -> str:
    n = (name or "").casefold()
    m = (material or "").casefold()
    t = float(thickness or 0)
    if any(x in m for x in ("техника", "металл", "покрытия", "искусственный камень")):
        return "OTHER"
    if "задняя" in n or "двп" in n or "хдф" in n:
        return "HDF"
    if ("мдф" in n or "фасад" in n) and 18 <= t <= 20:
        return "MDF"
    if any(x in m for x in ("лдсп", "kronospan", "egger", "lamarty")) and 15 <= t <= 17:
        return "LDSP"
    if "цвета" in m and 15 <= t <= 17:
        return "LDSP"
    return "OTHER"


def decor(material: str) -> str:
    return material.replace("\\", "/").split("/")[-1][:60]


def main() -> int:
    rows = list(csv.DictReader((ROOT / "bom" / "details_panels.csv").open(encoding="utf-8-sig")))
    items = []
    for row in rows:
        k = kind(row["name"], row["material"], float(row.get("t_mm") or 0))
        if k in {"OTHER", "TECH", "STONE"}:
            continue
        try:
            w = int(float(row["w_mm"]))
            h = int(float(row["h_mm"]))
            t = float(row["t_mm"])
            q = int(float(row["qty"]))
        except (TypeError, ValueError):
            continue
        if w <= 0 or h <= 0 or q <= 0:
            continue
        items.append({"name": row["name"], "material": row["material"], "kind": k,
                      "w": w, "h": h, "t": t, "qty": q, "decor": decor(row["material"])})
    by_kind = Counter(i["kind"] for i in items)
    qty_kind = Counter({k: sum(i["qty"] for i in items if i["kind"] == k) for k in by_kind})
    groups: dict[tuple, list] = defaultdict(list)
    for item in items:
        groups[(item["kind"], item["decor"], item["t"])].append(item)
    sheet_rows = []
    total_sheets = 0
    total_edge_m = 0.0
    edge08_m = 0.0
    edge04_m = 0.0
    facade_area = 0.0
    for (k, dec, t), group in sorted(groups.items()):
        if k not in ("LDSP", "HDF", "MDF"):
            continue
        material = "ЛДСП" if k == "LDSP" else ("ХДФ" if k == "HDF" else "МДФ")
        sheet = SHEETS["LDS P" if k == "LDSP" else k]
        parts = []
        for item in group:
            w, h = item["w"], item["h"]
            # Текстуру не переворачиваем: для древесного декора длинная сторона
            # ориентируется по длине листа, для однотонного поворот допустим.
            wood = "kronospan" in item["material"].casefold() or "wią" in item["material"].casefold()
            if wood and h > sheet[1] and w <= sheet[1]:
                w, h = h, w
            parts.append(Part(id="", module_id="real", name=item["name"], material=material,
                              width_mm=w, height_mm=h, thickness_mm=t,
                              quantity=item["qty"], grain_direction="texture" if wood else None))
        nest = nest_parts_guillotine(parts, {material: sheet}, grain_locked=False)
        total_sheets += nest.sheets_count
        for item in group:
            # Кромка: фасады 0,8 по периметру; корпус — передняя 0,8,
            # остальные торцы 0,4; ХДФ не кромится.
            if k == "HDF":
                length = 0.0
            elif k == "MDF":
                length = 2 * (item["w"] + item["h"]) / 1000 * item["qty"]
                edge08_m += length
                facade_area += item["w"] * item["h"] * item["qty"] / 1_000_000
            else:
                length = ((item["w"] + 2 * item["h"]) / 1000) * item["qty"]
                edge08_m += item["w"] / 1000 * item["qty"]
                edge04_m += 2 * item["h"] / 1000 * item["qty"]
            total_edge_m += length
        sheet_rows.append({"kind": k, "decor": dec, "thickness": t,
                           "unique": len(group), "qty": sum(i["qty"] for i in group),
                           "sheets": nest.sheets_count, "unplaced": nest.unplaced})
    material_cost = total_sheets * 6650.0  # консервативно; ниже разбивка по типам
    material_cost = sum(
        row["sheets"] * (6650.0 if row["kind"] == "LDSP" else 1500.0 if row["kind"] == "HDF" else 0)
        for row in sheet_rows
    )
    facade_cost = facade_area * 9700.0  # EVOSOFT 18 мм, м²
    edge_cost = edge08_m * 34.0 + edge04_m * 17.5
    hardware_lines = []
    for line in (ROOT / "source" / "elements.txt").read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name, raw_qty = parts[0].strip(), parts[1].strip()
        try:
            qty = float(raw_qty)
        except ValueError:
            continue
        low = name.casefold()
        price = 0.0
        if "петля" in low:
            price = 357.0
        elif "ножка" in low:
            price = 50.0
        elif "подвес" in low:
            price = 120.0
        elif "ручка" in low:
            price = 550.0
        elif "aventos" in low or "подъем" in low:
            price = 250.0
        elif "саморез" in low:
            price = 2.0
        elif "профиль" in low:
            price = 3550.0
        if qty > 0:
            hardware_lines.append({"name": name, "qty": qty, "price": price or None, "amount": qty * price, "missing": price <= 0})
    avent = [x for x in hardware_lines if "aventos" in x["name"].casefold()]
    if avent:
        hardware_lines = [x for x in hardware_lines if x not in avent]
        hardware_lines.append({"name": "AVENTOS HK-XS: комплект (3 компонента)", "qty": 1,
                               "price": None, "amount": 0, "missing": True})
    hardware_cost = sum(item["amount"] for item in hardware_lines)
    cost = calculate_cost(material_cost=material_cost, edge_cost=edge_cost,
                          facade_cost=facade_cost, hardware_cost=hardware_cost)
    cost35 = calculate_cost(material_cost=material_cost, edge_cost=edge_cost,
                            facade_cost=facade_cost, hardware_cost=hardware_cost,
                            profit_rate=0.35)
    payload = {
        "unique": len(items), "qty": sum(i["qty"] for i in items),
        "by_kind": dict(by_kind), "qty_by_kind": dict(qty_kind),
        "excluded": {"tech": sum(1 for r in rows if kind(r["name"], r["material"], float(r.get("t_mm") or 0)) == "TECH"),
                     "stone": sum(1 for r in rows if kind(r["name"], r["material"], float(r.get("t_mm") or 0)) == "STONE"),
                     "other": sum(1 for r in rows if kind(r["name"], r["material"], float(r.get("t_mm") or 0)) == "OTHER")},
        "groups": sheet_rows, "sheets": total_sheets,
        "edge_m": round(total_edge_m, 2), "edge08_m": round(edge08_m, 2), "edge04_m": round(edge04_m, 2), "facade_m2": round(facade_area, 3),
        "material_cost": round(material_cost, 2), "facade_cost": round(facade_cost, 2),
        "edge_cost": round(edge_cost, 2), "hardware_cost": round(hardware_cost, 2),
        "hardware_lines": hardware_lines,
        "hardware_missing": [x for x in hardware_lines if x["missing"]],
        "cost30": asdict(cost),
        "cost35": asdict(cost35),
        "cost_price": cost.cost_price, "subtotal": cost.subtotal,
        "final_cash": cost.final_cash, "final_noncash": cost.final_noncash,
        "assumptions": [
            "Уникальные позиции — строки; единицы — сумма количества.",
            "Кромка: фасады 0,8 по периметру; корпус передняя 0,8 + два торца 0,4; ХДФ без кромки.",
            "Фасады: площадь MDF 19 мм; цена EVOSOFT 9700 ₽/м².",
            "Листы: ЛДСП 2800×2070, ХДФ 2800×2070, МДФ 2800×1220.",
            "Техника и камень исключены из раскроя.",
        ],
    }
    (ROOT / "AUDIT_ECONOMICS.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("unique", "qty", "by_kind", "qty_by_kind", "sheets", "edge_m", "facade_m2", "cost_price", "final_cash")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
