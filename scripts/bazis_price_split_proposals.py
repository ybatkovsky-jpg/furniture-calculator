"""Конкретные предложения по разделению неоднозначных позиций прайса.

Только читает SQLite и пишет отчёт. Рабочая БД не изменяется; цены и
характеристики, которых нет в подтверждённых источниках, не выдумываются.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _rows(connection: sqlite3.Connection, query: str, params=()) -> list[dict]:
    connection.row_factory = sqlite3.Row
    return [dict(row) for row in connection.execute(query, params)]


def _article(row: dict) -> str:
    return str(row.get("sku") or row.get("internal_id") or f"ID-{row['id']}")


def proposals(db_path: Path) -> list[dict]:
    connection = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    try:
        active = _rows(
            connection,
            "select id, name, category, brand, unit_price, price_unit, "
            "thickness_mm, sheet_width_mm, sheet_height_mm, metadata_json, "
            "sku, internal_id from price_items where is_active=1 order by id",
        )
        result: list[dict] = []

        for row in active:
            name = str(row["name"] or "")
            article = _article(row)
            if row["category"] == "ЛДСП" and row["thickness_mm"] is None:
                children = []
                for thickness in (16, 32):
                    children.append({
                        "proposed_article": f"{article}-{thickness}",
                        "name": f"{name} {thickness} мм",
                        "thickness_mm": thickness,
                        "sheet_width_mm": row["sheet_width_mm"],
                        "sheet_height_mm": row["sheet_height_mm"],
                        "unit_price": None,
                        "price_unit": "лист",
                        "action": "подтвердить цену и формат у поставщика",
                    })
                if row["id"] == 302:
                    # Это предложение, а не утверждённая характеристика:
                    # в КП 29.06 Lamarty указан 16 мм, но строка прайса
                    # толщину не содержит.
                    children[0]["unit_price"] = 5100.0
                    children[0]["action"] = (
                        "проверить, что 5 100 ₽/лист из сметы 29.06 относится "
                        "к 16 мм; до проверки не применять"
                    )
                    children[1]["action"] = "запросить цену 32 мм у поставщика"
                result.append({
                    "kind": "ldsp_thickness",
                    "price_item_id": row["id"],
                    "article": article,
                    "name": name,
                    "problem": "не указана толщина плиты; 16 и 32 мм нельзя смешивать",
                    "proposed_split": children,
                })
            if (
                row["category"] == "Кромка"
                and row["unit_price"] is None
                and re.search(r"(?:42|43)\s*(?:мм|mm|\*)", name, re.IGNORECASE)
            ):
                width_match = re.search(
                    r"(?:42|43)\s*(?:мм|mm|\*)", name, re.IGNORECASE
                ) or re.search(r"\*(\d{2,3})(?:\D|$)", name)
                width = 43 if "43" in width_match.group(0) else 42
                result.append({
                    "kind": "edge_43",
                    "price_item_id": row["id"],
                    "article": article,
                    "name": name,
                    "problem": "цена отсутствует; не заданы ширина/толщина кромки",
                    "proposed_split": [{
                        "proposed_article": article,
                        "name": f"{name} 0,4×{width} мм",
                        "width_mm": width,
                        "thickness_mm": 0.4,
                        "unit_price": None,
                        "price_unit": "м",
                        "action": (
                            f"ширина {width} мм из названия; толщина 0,4 мм "
                            "требует подтверждения по коду K04; запросить "
                            "цену, не подменять 19-мм"
                        ),
                    }],
                })
            if row["id"] == 496:
                result.append({
                    "kind": "tabletop_unit",
                    "price_item_id": row["id"],
                    "article": article,
                    "name": name,
                    "problem": (
                        "категория «Подрядчики», цена 10 000 ₽/шт, CAD даёт "
                        "столешницу 38 мм площадью в м²; единицы не совпадают"
                    ),
                    "proposed_split": [
                        {
                            "proposed_article": f"{article}-M2",
                            "name": "Столешница ЛДСП 38 мм (по размеру, м²)",
                            "thickness_mm": 38,
                            "unit_price": None,
                            "price_unit": "м²",
                            "action": "перенести в «Столешницы», запросить ₽/м²",
                        },
                        {
                            "proposed_article": f"{article}-PIECE",
                            "name": "Столешница ЛДСП 38 мм (фиксированный размер, шт)",
                            "thickness_mm": 38,
                            "unit_price": 10000.0,
                            "price_unit": "шт",
                            "action": "указать длину×ширину; только после этого сопоставлять с ST/38",
                        },
                    ],
                })
            if row["category"] == "Ящики" and row["price_unit"] == "м":
                result.append({
                    "kind": "drawer_unit",
                    "price_item_id": row["id"],
                    "article": article,
                    "name": name,
                    "problem": "ящик продаётся в «м», а комплект ящика — штучный",
                    "proposed_split": [
                        {
                            "proposed_article": f"{article}-SET",
                            "name": f"{name} — комплект",
                            "unit_price": None,
                            "price_unit": "шт",
                            "action": "подтвердить комплектность и цену за комплект",
                        },
                        {
                            "proposed_article": f"{article}-RAIL",
                            "name": "Релинг 1 м (отдельная позиция)",
                            "unit_price": None,
                            "price_unit": "м",
                            "action": "запросить цену релинга за метр",
                        },
                    ],
                })

        for row in active:
            if row["category"] != "Петли" or not row["brand"]:
                continue
            result.append({
                "kind": "hinge_spec",
                "price_item_id": row["id"],
                "article": _article(row),
                "name": row["name"],
                "problem": (
                    "нет подтверждённых характеристик для проверки по массе, "
                    "материалу, типу открывания и производителю"
                ),
                "proposed_split": [{
                    "proposed_article": _article(row),
                    "name": row["name"],
                    "metadata_json": {
                        "manufacturer": row["brand"],
                        "mount": (
                            "накладная" if "накладн" in str(row["name"]).casefold()
                            else "вкладная" if "вкладн" in str(row["name"]).casefold()
                            else None
                        ),
                        "max_door_mass_kg": None,
                        "door_material": [],
                        "opening_angle_deg": None,
                    },
                    "action": (
                        "взять из паспорта производителя: тип монтажа, "
                        "допустимая масса двери, материал фасада, угол"
                    ),
                }],
            })

        for row in active:
            if row["category"] != "Ящики" or row["price_unit"] != "шт":
                continue
            result.append({
                "kind": "drawer_dimensions",
                "price_item_id": row["id"],
                "article": _article(row),
                "name": row["name"],
                "problem": "нет фактических монтажных размеров системы",
                "proposed_split": [{
                    "proposed_article": _article(row),
                    "name": row["name"],
                    "metadata_json": {
                        "outer_width_mm": None,
                        "outer_height_mm": None,
                        "outer_depth_mm": None,
                        "nominal_width_mm": None,
                        "installation_type": None,
                    },
                    "action": "заполнить паспортные наружные габариты и ширину серии",
                }],
            })
        return result
    finally:
        connection.close()


def render_markdown(items: list[dict]) -> str:
    lines = [
        "# Предложения по разделению неоднозначных позиций прайса",
        "",
        "Рабочая БД не изменялась. Это проект разделения и запроса данных; "
        "цены без подтверждённого источника оставлены пустыми.",
        "",
        "| № | Артикул | Позиция | Проблема | Предложение |",
        "|---:|---|---|---|---|",
    ]
    for index, item in enumerate(items, 1):
        actions = "; ".join(
            f"{child.get('name')} ({child.get('action')})"
            for child in item["proposed_split"]
        )
        lines.append(
            f"| {index} | `{item['article']}` | {item['name'].replace(chr(10), ' ')} | "
            f"{item['problem']} | {actions} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    items = proposals(args.db)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "BAZIS_PRICE_SPLIT_PROPOSALS.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out_dir / "BAZIS_PRICE_SPLIT_PROPOSALS.md").write_text(
        render_markdown(items), encoding="utf-8"
    )
    print(f"proposals={len(items)} out={args.out_dir}")


if __name__ == "__main__":
    main()
