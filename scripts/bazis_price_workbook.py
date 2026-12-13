"""Единый Excel по ценам и параметрике для менеджера."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT = Path("docs/bazis")
OUT = ROOT / "PRICE_MAPPING.xlsx"


def main() -> int:
    cost = json.loads((ROOT / "cost_partial.json").read_text(encoding="utf-8"))
    mapping = list(csv.DictReader((ROOT / "PRICE_MAPPING.csv").open(encoding="utf-8-sig")))
    counts = Counter(row["status"] for row in mapping)
    wb = Workbook()
    ws = wb.active
    ws.title = "Сводка"
    ws.append(["Показатель", "Значение"])
    ws.append(["Частичная стоимость, ₽", cost["known_cost_rub"]])
    ws.append(["Несопоставлено позиций", cost["missing_count"]])
    for status, count in counts.items():
        ws.append([f"Статус: {status}", count])
    ws.append([])
    ws.append(["Файл", "PRICE_MAPPING.xlsx"])
    ws.append(["Политика цен", "не менялась"])
    for cell in ws[1]:
        cell.font = Font(bold=True)

    prices = wb.create_sheet("Цены")
    prices.append(["Позиция", "Кол-во", "Ед.", "Цена, ₽", "Сумма, ₽", "Примечание"])
    for line in cost["lines"]:
        prices.append([line["item"], line["qty"], line["unit"], line["price"], line["amount"], line["note"]])
    for cell in prices[1]:
        cell.font = Font(bold=True)

    missing = wb.create_sheet("Несопоставлено")
    missing.append(["Позиция", "Объектов", "Материал", "Статус", "Причина", "Артикул", "Бренд", "ЕдИзм", "Цена, ₽", "Комментарий"])
    for row in mapping:
        missing.append([row["position"], row["objects"], row["material"], row["status"], row["reason"], "", "", "", "", ""])
    for cell in missing[1]:
        cell.font = Font(bold=True)
    fill = PatternFill("solid", fgColor="FFF2CC")
    for row in missing.iter_rows(min_row=2, max_row=missing.max_row, min_col=6, max_col=9):
        for cell in row:
            cell.fill = fill

    variants = wb.create_sheet("Параметрика")
    variants.append(["Вариант", "W", "H", "D", "Полки", "Фасады", "Панелей",
                     "Кромка, м", "Петли", "Ручки", "Полкодержатели", "Файл модели"])
    bom_path = ROOT / "parametric" / "BOM_SUMMARY.json"
    bom = {row["name"]: row for row in json.loads(bom_path.read_text(encoding="utf-8"))} if bom_path.exists() else {}
    for path in sorted((ROOT / "parametric").glob("*.json")):
        if path.name.endswith("_BOM.json") or path.name == "BOM_SUMMARY.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        p = data.get("parameters") or {}
        extra = bom.get(path.stem, {})
        variants.append([data.get("name"), p.get("width"), p.get("height"), p.get("depth"),
                         p.get("shelves"), p.get("doors"), data.get("panel_count"),
                         extra.get("edge_m"), extra.get("hinges"), extra.get("handles"),
                         extra.get("shelf_supports"), f"parametric/models/{path.stem}.b3d"])
    for cell in variants[1]:
        cell.font = Font(bold=True)

    wb.save(OUT)
    print(OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
