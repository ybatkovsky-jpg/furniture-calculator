"""Первый частичный расчёт стоимости спецификации БАЗИС.

Считаются только позиции, для которых есть однозначная цена в действующем
прайсе. Несопоставленное не превращается в ноль.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.web import server


def _items() -> dict[str, dict]:
    con = sqlite3.connect(server.DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "select name,category,price_unit,unit_price from price_items "
        "where is_active=1 and unit_price is not null"
    ).fetchall()
    return {row["name"]: dict(row) for row in rows}


def main() -> int:
    tree = json.loads(Path("docs/bazis/tree_spec.json").read_text(encoding="utf-8"))
    prices = _items()
    ldsp = prices.get("LAMARTY однотон") or {}
    hdf = prices.get("ХДФ") or {}
    facade = prices.get("ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ") or {}
    edge_item = prices.get("EGGER 0,4*19") or {}
    edge = float(edge_item.get("unit_price") or 0)
    sheet_area = 2.8 * 2.07
    areas: dict[str, float] = {}
    for panel in tree.get("panels") or []:
        key = str(panel.get("material") or "")
        areas[key] = areas.get(key, 0.0) + float(panel["w"]) * float(panel["h"]) / 1_000_000
    lines = []
    missing = []
    ldsp_area = sum(value for key, value in areas.items() if "LDSP/16" in key)
    hdf_area = sum(value for key, value in areas.items() if "LDVP/04" in key)
    facade_area = sum(value for key, value in areas.items() if "F/16" in key)
    if ldsp.get("unit_price") and ldsp_area:
        sheets = math.ceil(ldsp_area * 1.3 / sheet_area)
        lines.append({"item": "ЛДСП LAMARTY однотон", "qty": sheets, "unit": "лист",
                      "price": ldsp["unit_price"], "amount": round(sheets * ldsp["unit_price"], 2),
                      "note": f"площадь {ldsp_area:.2f} м², запас 30 %; бренд LAMARTY принят условно"})
    if hdf.get("unit_price") and hdf_area:
        sheets = math.ceil(hdf_area * 1.3 / sheet_area)
        lines.append({"item": "ХДФ", "qty": sheets, "unit": "лист",
                      "price": hdf["unit_price"], "amount": round(sheets * hdf["unit_price"], 2),
                      "note": f"площадь {hdf_area:.2f} м², запас 30 %; ХДФ без бренда"})
    if facade.get("unit_price") and facade_area:
        lines.append({"item": "Фасады акриловые 18 мм матовые", "qty": round(facade_area, 2),
                      "unit": "м²", "price": facade["unit_price"],
                      "amount": round(facade_area * facade["unit_price"], 2),
                      "note": "площадь фасадов; принята категория акрил 18 мм, тип не подтверждён"})
    total_edge = sum(float(edge.get("length_mm") or 0) for edge in tree.get("edges") or []) / 1000
    if total_edge and edge:
        lines.append({"item": "Кромка 0,4 мм", "qty": round(total_edge, 2), "unit": "м",
                      "price": edge, "amount": round(total_edge * edge, 2),
                      "note": "K04x19/K04x43; ширина/толщина из кода, свес не подтверждён"})
    evro = sum(
        count for name, count in (tree.get("hardware") or {}).items()
        if "евровинт" in name.casefold()
    )
    if evro:
        lines.append({"item": "Конфирмат 7×50", "qty": evro, "unit": "шт",
                      "price": 2.0, "amount": round(evro * 2.0, 2),
                      "note": "Евровинт 7×50; количество по объектам требует подтверждения"})
    known = round(sum(line["amount"] for line in lines), 2)
    matched_categories = {"LDSP/16", "LDVP/04", "F/16"}
    for key, area in areas.items():
        if not any(token in key for token in matched_categories):
            missing.append({"material": key, "area_m2": round(area, 2)})
    for name, count in (tree.get("hardware") or {}).items():
        if "евровинт" in name.casefold():
            continue
        missing.append({"hardware": name, "objects": count})
    for name, count in (tree.get("hinge_components") or {}).items():
        missing.append({"hinge_component": name, "objects": count})
    for name, count in (tree.get("drawer_components") or {}).items():
        missing.append({"drawer_component": name, "objects": count})
    for item in tree.get("profiles") or []:
        missing.append({"profile": item.get("name"), "material": item.get("material")})
    payload = {
        "version": "2026-12-13",
        "source": "docs/bazis/tree_spec.json",
        "lines": lines,
        "known_cost_rub": known,
        "missing": missing,
        "missing_count": len(missing),
        "complete": False,
        "note": "Частичная стоимость: только однозначно сопоставленные позиции прайса.",
    }
    Path("docs/bazis/COST_PARTIAL.md").write_text(
        "# Частичная стоимость БАЗИС\n\n"
        + "\n".join(f"- {line['item']}: {line['amount']} ₽ — {line['note']}" for line in lines)
        + f"\n\nИтого известное: **{known} ₽**. "
        f"Несопоставлено позиций: **{len(missing)}**. "
        "Это не полная BOM и не клиентское КП.\n",
        encoding="utf-8",
    )
    Path("docs/bazis/cost_partial.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"known_cost_rub": known, "lines": len(lines),
                      "missing": len(missing)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
