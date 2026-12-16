"""Извлечь правила для sales-MVP из архива PRO100 и действующего прайса.

Скрипт только читает локальный архив/БД и пишет машинно-читаемые JSON.
Он не меняет БД, финансовую политику и библиотечные оригиналы.

Запуск:
    .\\.venv\\Scripts\\python.exe scripts\\extract_sales_rules.py
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.source_construction import (
    load_elements_report,
    load_source_panels,
)

OUT_DIR = ROOT / "docs" / "sales_rules"
DB_PATH = ROOT / "data" / "furniture.db"

ARCHIVE_FIVE = (
    "Кухня Полина",
    "Кухня Истомина 23 УГЛОВАЯ",
    "Кухня со скрытыми ящиками",
    "Кухня AGT 384",
    "Кухня без верхних шкафов с витриной",
)

HARDWARE_CATEGORIES = (
    "Петли",
    "Подъёмники",
    "Направляющие",
    "Ящики",
    "GOLA",
    "Крепёж",
    "Ручки",
    "Комплектующие",
    "Сушки",
    "Бутылочницы",
    "Подсветка",
)


def _load(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _kit_scope(name: str, category: str) -> str | None:
    text = name.casefold()
    if category == "Ящики":
        return "drawer_system"
    if category == "Подъёмники":
        return "lift_system"
    if category == "Петли" and "подъемник" in text:
        return "lift_system"
    if "комплект" in text or ("+" in name and "петл" in text):
        return "component_kit"
    return None


def _kit(name: str, category: str) -> bool:
    return _kit_scope(name, category) is not None


def _components(name: str, category: str) -> list[str]:
    if not _kit(name, category):
        return []
    parts = [
        part.strip()
        for part in name.replace("+", " + ").split(" + ")
        if part.strip()
    ]
    return parts if len(parts) > 1 else []


def hardware_catalog() -> list[dict[str, Any]]:
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        placeholders = ",".join("?" for _ in HARDWARE_CATEGORIES)
        rows = connection.execute(
            "select id,name,category,brand,manufacturer,unit_price,price_unit,"
            "sku,internal_id,manufacturer_sku,length_mm,thickness_mm,"
            "metadata_json,confirmation_status,requires_manual_price "
            "from price_items where is_active=1 and category in "
            f"({placeholders}) order by category,name,id",
            HARDWARE_CATEGORIES,
        ).fetchall()
    finally:
        connection.close()
    result = []
    for row in rows:
        name = str(row["name"] or "")
        category = str(row["category"] or "")
        metadata = row["metadata_json"]
        try:
            metadata = json.loads(metadata) if metadata else {}
        except (TypeError, ValueError):
            metadata = {}
        result.append({
            "id": row["id"],
            "article": (
                row["internal_id"] or row["sku"]
                or row["manufacturer_sku"] or f"CAT-{row['id']:05d}"
            ),
            "name": name,
            "category": category,
            "manufacturer": row["manufacturer"] or row["brand"],
            "brand": row["brand"],
            "purpose": category,
            "unit_price": row["unit_price"],
            "unit": row["price_unit"],
            "length_mm": row["length_mm"],
            "thickness_mm": row["thickness_mm"],
            "confirmation_status": row["confirmation_status"],
            "requires_manual_price": bool(row["requires_manual_price"]),
            "is_complete_kit": _kit(name, category),
            "kit_scope": _kit_scope(name, category),
            "kit_components": _components(name, category),
            "compatibility": metadata,
            "double_count_guard": (
                "use complete kit or its components, never both"
                if category in {"Ящики", "Подъёмники"}
                else ""
            ),
            "source": "data/furniture.db:price_items",
        })
    return result


def _facade_evidence(project: str) -> dict[str, Any]:
    folder = ROOT / "docs" / "pro100_reports" / project
    panels = load_source_panels(folder / "details.txt")
    elements = load_elements_report(folder / "elements.txt")
    hinge_rows = [
        row for row in elements
        if "петл" in str(row.get("name") or "").casefold()
    ]
    facades = [
        {
            "name": row["name"],
            "width_mm": row["width_mm"],
            "height_mm": row["height_mm"],
            "quantity": row["quantity"],
        }
        for row in panels
        if row["family"] == "facade"
        and row["height_mm"] >= 300
        and row["width_mm"] >= 150
    ]
    return {
        "project": project,
        "source_details": f"docs/pro100_reports/{project}/details.txt",
        "source_elements": f"docs/pro100_reports/{project}/elements.txt",
        "source_hinges": sum(float(row["quantity"]) for row in hinge_rows),
        "hinge_elements": hinge_rows,
        "named_facade_rows": [row for row in facades if row["name"]],
        "facade_rows_note": (
            "В PRO100 фасады могут называться пусто, «МДФ» или «Фасад»; "
            "строки фасадов не равны числу дверей без проверки."
        ),
    }


def main() -> int:
    catalog = hardware_catalog()
    dataset = _load(ROOT / "temp" / "dataset_map.json", [])
    manager_by_project = {
        str(row.get("project")): (row.get("matched") or {}).get("manager") or {}
        for row in dataset
    }
    archive = []
    for project in ARCHIVE_FIVE:
        fact = _facade_evidence(project)
        fact["manager"] = manager_by_project.get(project)
        archive.append(fact)
    kit_count = sum(1 for row in catalog if row["is_complete_kit"])
    rules = {
        "schema_version": "sales-technology-rules-1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "branch": "feature/sales-estimation-mvp",
        "scope": "pre-sale kitchen estimate; no B3D required",
        "sources": [
            "data/furniture.db:price_items (read-only)",
            "docs/pro100_reports/*/details.txt,elements.txt",
            "docs/bazis/working_library/raw/final_all_modules.json",
            "app/services/bazis_variant_construction.py::hinge_count_for_door",
            "app/services/furniture_defaults.py::FurnitureRules",
            "owner premium standard: soft-close hinged fronts, gaslift exception",
        ],
        "hinge_policy": {
            "source": (
                "app/services/bazis_variant_construction.py:34-40; "
                "existing production variant rule"
            ),
            "soft_close": True,
            "system_id": "124",
            "system_name": "Петля Hettich накладная с доводчиком",
            "system_price": 357.0,
            "system_source": "data/furniture.db:price_items id=124",
            "height_bands": [
                {"max_height_mm": 900, "quantity": 2},
                {"max_height_mm": 1200, "quantity": 3},
                {"max_height_mm": None, "quantity": 4},
            ],
            "manufacturer_limits": None,
            "requires_manufacturer_confirmation": True,
            "legacy_alternative": (
                "scripts/technological_reference.py uses 900/1600; "
                "not selected because newer variant rule uses 900/1200"
            ),
            "archive_examples": [
                "Кухня AGT 384: 5 фасадов 1267 мм и 20 петель в PRO100",
                "Кухня: 7 фасадов 439-615 мм и 14 петель",
            ],
        },
        "shelf_defaults": {
            "lower_base": 1,
            "upper_base": 1,
            "drawer_base": 0,
            "upper_glass": 3,
            "penal": 5,
            "source": (
                "docs/bazis/working_library/raw/final_all_modules.json: "
                "L1/L2=1, L3=0, U1/U2=3 стекло, U3=1, T1=5"
            ),
            "note": "Явно заданное значение (включая 0) важнее default.",
        },
        "drawer_policy": {
            "one_complete_system_per_confirmed_drawer_front": True,
            "complete_categories": ["Ящики"],
            "guide_categories": ["Направляющие"],
            "do_not_add_guides_when_complete_system_selected": True,
            "soft_close_required": True,
            "source": "owner premium standard + data/furniture.db",
            "price_catalog": "docs/sales_rules/PRICE_HARDWARE_SYSTEMS_2026-12-16.json",
        },
        "lift_policy": {
            "soft_close_required": True,
            "gaslift_exception": True,
            "gaslift_article": "274",
            "gaslift_name": "газлифты",
            "gaslift_price": 250.0,
            "complete_kit_categories": ["Подъёмники", "Петли"],
            "source": "owner premium standard + data/furniture.db",
            "note": "Не считать количество подъёмников без выбранной системы.",
        },
        "module_services": {
            "lower_sink": "sink_services",
            "lower_oven": "appliance_space",
            "tall_fridge": "appliance_space",
            "source": "app/services/sales_filling.py",
        },
        "filling_policy": {
            "one_kitchen_scope": True,
            "one_primary_cutlery_organizer": True,
            "deep_drawers_in_cooking_zone": "cooking_storage",
            "hidden_content_is_proposal_only": True,
            "source": "app/services/sales_filling.py + owner standard",
        },
        "archive_evidence": archive,
        "hardware_catalog_rows": len(catalog),
        "complete_kit_rows": kit_count,
        "unconfirmed": [
            "manufacturer max door mass/height for selected hinge",
            "complete drawer system width/load compatibility",
            "lift mechanism load/weight compatibility",
        ],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "TECHNOLOGY_RULES_2026-12-16.json").write_text(
        json.dumps(rules, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (OUT_DIR / "PRICE_HARDWARE_SYSTEMS_2026-12-16.json").write_text(
        json.dumps({
            "schema_version": "sales-hardware-catalog-1.0",
            "generated_at": rules["generated_at"],
            "source": "data/furniture.db:price_items",
            "rows": catalog,
        }, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(
        "rules:", len(catalog), "price rows;",
        kit_count, "complete kits;",
        len(archive), "archive kitchens",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
