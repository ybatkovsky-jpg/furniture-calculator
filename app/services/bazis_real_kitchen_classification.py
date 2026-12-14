"""Классификация всех строк PRO100 REAL-KITCHEN-02.

Каждая строка относится ровно к одной категории: мебель, фурнитура,
технологическая деталь, оборудование или исключённый контекст. Фурнитура
приходит из ``elements.txt``, строки ``details.txt`` — это детали/панели.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALL_ROWS_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02"
    / "pro100_all_rows_2026-12-15.json"
)
INVENTORY_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02" / "source_inventory.json"
)
CATEGORIES = (
    "мебель",
    "фурнитура",
    "технологическая деталь",
    "оборудование",
    "исключённый контекст",
)


def classify_row(row: dict) -> str:
    material = str(row.get("material") or "")
    name = str(row.get("name") or "").casefold()
    low_material = material.casefold()
    if material.startswith(("Покрытия", "Искусственный камень")):
        return "исключённый контекст"
    if material.startswith("Техника"):
        return "оборудование"
    if material.startswith("Металл"):
        return "технологическая деталь"
    if "профиль" in name or name.startswith("80.g"):
        return "технологическая деталь"
    if material.startswith(("Цвета", "ЛДСП")):
        return "мебель"
    if "хдф" in low_material or "двп" in low_material:
        return "мебель"
    return "исключённый контекст"


def load_all_rows(path: str | Path | None = None) -> dict:
    target = Path(path) if path is not None else ALL_ROWS_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def build_classification(
    rows_data: dict | None = None,
    *,
    hardware_items: list[dict] | None = None,
) -> dict:
    data = rows_data if rows_data is not None else load_all_rows()
    rows = []
    for row in data.get("rows") or []:
        category = classify_row(row)
        if category not in CATEGORIES:
            raise ValueError(f"неизвестная категория строки: {category}")
        rows.append({
            "row_id": str(row.get("row_id") or ""),
            "source_line": row.get("source_line"),
            "name": str(row.get("name") or ""),
            "material": str(row.get("material") or ""),
            "width_mm": row.get("width_mm"),
            "height_mm": row.get("height_mm"),
            "thickness_mm": row.get("thickness_mm"),
            "quantity": int(float(row.get("quantity") or 0)),
            "category": category,
            "in_106_registry": bool(row.get("in_106_registry", True)),
        })
    canonical = [row for row in rows if row["in_106_registry"]]
    extra = [row for row in rows if not row["in_106_registry"]]
    if hardware_items is None:
        inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
        hardware_items = (inventory.get("hardware") or {}).get("items") or []
    hardware = [
        {
            "name": str(item.get("name") or ""),
            "quantity": float(item.get("quantity") or 0),
            "unit": str(item.get("unit") or "шт"),
            "category": "фурнитура",
            "source": "PRO100 elements.txt",
        }
        for item in hardware_items
    ]
    return {
        "schema_version": "real-kitchen-02-source-classification-1.0",
        "project": "REAL-KITCHEN-02",
        "categories": list(CATEGORIES),
        "summary": {
            "all_rows": len(rows),
            "all_units": sum(row["quantity"] for row in rows),
            "canonical_106_rows": len(canonical),
            "canonical_106_units": sum(row["quantity"] for row in canonical),
            "extra_stoevaya_rows": len(extra),
            "extra_stoevaya_units": sum(row["quantity"] for row in extra),
            "canonical_by_category": dict(Counter(
                row["category"] for row in canonical
            )),
            "all_by_category": dict(Counter(row["category"] for row in rows)),
            "hardware_positions": len(hardware),
            "hardware_units": sum(item["quantity"] for item in hardware),
        },
        "detail_rows": rows,
        "hardware_rows": hardware,
    }


def write_classification(data: dict, directory: str | Path) -> Path:
    target = Path(directory) / "SOURCE_CLASSIFICATION_2026-12-15.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return target


__all__ = [
    "ALL_ROWS_PATH",
    "CATEGORIES",
    "INVENTORY_PATH",
    "build_classification",
    "classify_row",
    "load_all_rows",
    "write_classification",
]
