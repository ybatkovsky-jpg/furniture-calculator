"""Отчёты интеграции БАЗИС: панели 72→56 и разбор неподтверждённых позиций.

Скрипт ничего не считает заново и не меняет БД:

* дерево БАЗИС классифицируется тем же `tree_to_spec`, что и расчёт;
* неподтверждённые позиции берутся из `tiers.json` (этап 4) и делятся на
  пять классов: нет цены / цена есть без сопоставления / количество не
  подтверждено / несовместимые характеристики / технологическая операция;
* для «цена есть без сопоставления» показываются реальные позиции прайса;
* для справки ищутся совпадения в прошлых проектных сметах `Olga_project`.

Прайс открывается только на чтение (SQLite `mode=ro`).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CATEGORY_TITLES = {
    "missing_price": "1. Действительно отсутствующие цены",
    "price_not_mapped": "2. Существующие цены без сопоставления",
    "quantity_unverified": "3. Неподтверждённые количества",
    "material_incompatible": "4. Несовместимые материалы",
    "technology_operation": "5. Технологические операции",
}

REASON_CATEGORY = {
    "no_exact_price_match": "missing_price",
    "price_exists_unmapped": "price_not_mapped",
    "ambiguous_price_item": "price_not_mapped",
    "unit_conversion_required": "price_not_mapped",
    "incompatible_price_unit": "material_incompatible",
    "ambiguous_or_incompatible_mapping": "material_incompatible",
    "panel_geometry_or_thickness_unverified": "material_incompatible",
    "panel_material_rule_unverified": "material_incompatible",
    "no_compatible_tier_material": "material_incompatible",
    "edge_dimensions_unverified": "material_incompatible",
    "hardware_purchase_quantity_unverified": "quantity_unverified",
    "drawer_system_width_unverified": "price_not_mapped",
    "drawer_system_geometry_unverified": "quantity_unverified",
    "drawer_system_not_in_catalog": "missing_price",
    "drawer_component_candidate": "material_incompatible",
    "drawer_system_candidate": "material_incompatible",
    "profile_candidate": "material_incompatible",
    "edge_list_unverified": "technology_operation",
    "sheet_format_missing": "technology_operation",
    "grain_convention_unverified": "technology_operation",
    "sheet_nesting_incomplete": "technology_operation",
    "material_identity_missing": "technology_operation",
    "unresolved_geometry": "technology_operation",
    "invalid": "technology_operation",
}


def _norm(value: object) -> str:
    text = str(value or "").casefold().replace("ё", "е")
    text = text.replace("\\r", " ").replace("\\n", " ")
    return " ".join(re.sub(r"[^0-9a-zа-я]+", " ", text).split())


def _tokens(value: object) -> set[str]:
    return {token for token in _norm(value).split() if len(token) >= 4}


def load_price_catalog(db_path: Path) -> list[dict]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select id, name, category, unit_price, price_unit, sku, internal_id, "
            "thickness_mm, metadata_json from price_items "
            "where is_active=1 and unit_price is not null and unit_price > 0"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def similar_prices(source: str, catalog: list[dict], limit: int = 5) -> list[dict]:
    """Позиции прайса с тем же назначением (по словам), но другим названием."""
    tokens = _tokens(source)
    if not tokens:
        return []
    scored = []
    for item in catalog:
        item_tokens = _tokens(item.get("name"))
        common = tokens & item_tokens
        if common:
            scored.append((len(common), item))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "category": item.get("category"),
            "unit_price": item.get("unit_price"),
            "price_unit": item.get("price_unit"),
            "sku": item.get("sku"),
            "internal_id": item.get("internal_id"),
            "matched_tokens": sorted(tokens & _tokens(item.get("name"))),
        }
        for _, item in scored[:limit]
    ]


def project_estimate_refs(keywords: list[str], limit_files: int = 40) -> dict[str, list[dict]]:
    """Найти упоминания позиции в прошлых сметах Olga_project (только чтение)."""
    result: dict[str, list[dict]] = defaultdict(list)
    try:
        import openpyxl
    except ImportError:  # pragma: no cover - окружение без openpyxl
        return result
    files = sorted((ROOT / "Olga_project").rglob("*.xlsx"))[:limit_files]
    for path in files:
        try:
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:  # noqa: BLE001, S112 - повреждённая книга не должна ронять отчёт
            continue
        try:
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    text = " ".join(str(cell) for cell in row if isinstance(cell, str))
                    normalized = _norm(text)
                    for keyword in keywords:
                        if _norm(keyword) not in normalized:
                            continue
                        numbers = [
                            cell for cell in row
                            if isinstance(cell, (int, float)) and not isinstance(cell, bool)
                        ]
                        if numbers:
                            result[keyword].append({
                                "file": str(path.relative_to(ROOT)),
                                "sheet": sheet.title,
                                "row": normalized[:180],
                                "numbers": numbers[:6],
                            })
        finally:
            workbook.close()
    return result


def _write_panel_report(tree_path: Path, out_dir: Path) -> dict:
    import sys

    sys.path.insert(0, str(ROOT))
    from app.services.bazis_tree_import import tree_to_spec

    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    spec = tree_to_spec(tree)
    inventory = spec.products[0]["object_inventory"]
    geometry_indexes = [
        index for index, obj in enumerate(tree.get("objects") or [])
        if obj.get("w") is not None and obj.get("h") is not None
        and obj.get("thickness") is not None
    ]
    included_paths = {
        str(panel.get("source_path")) for panel in spec.products[0]["panels"]
    }
    rows = []
    for index in geometry_indexes:
        obj = tree["objects"][index]
        classification = inventory[index]["classification"]
        included = str(obj.get("path")) in included_paths
        if included:
            reason = "листовая панель: положительная толщина, ширина и высота"
        elif classification == "profile_candidate":
            reason = (
                "профиль/металл: отрицательная толщина или материал "
                "Хром/Чёрный/Металл; листовой панелью не является"
            )
        elif classification.startswith("drawer_system"):
            reason = (
                "заводская система ящиков: не листовая панель, размер "
                "подбирается по номинальной ширине, а не раскраивается"
            )
        else:
            reason = "не прошёл проверку листовой панели"
        rows.append({
            "index": index,
            "path": obj.get("path"),
            "name": str(obj.get("name") or "").replace("\r", " / "),
            "material": str(obj.get("material") or "").replace("\r", " / "),
            "w_mm": obj.get("w"),
            "h_mm": obj.get("h"),
            "thickness_mm": obj.get("thickness"),
            "classification": classification,
            "included": included,
            "reason": reason,
        })
    excluded = [row for row in rows if not row["included"]]
    counts = Counter(row["classification"] for row in excluded)

    lines = [
        "# Сверка панельных объектов БАЗИС: 72 → 56",
        "",
        (f"Источник: `{tree_path.name}`. Классификация — `tree_to_spec`, "
        "тот же импорт, что и в расчёте. Это не технологу-подтверждённая "
        "деталировка: `complete=false`."),
        "",
        "## Итог",
        "",
        f"- объектов с геометрией (w/h/thickness): **{len(rows)}**;",
        f"- листовых панелей: **{len(rows) - len(excluded)}**;",
        f"- исключено: **{len(excluded)}**;",
    ]
    for classification, count in sorted(counts.items()):
        lines.append(f"- `{classification}`: {count}.")
    lines += [
        "",
        "## Исключённые объекты (по одному)",
        "",
        "| # | Путь | Объект | Материал | Ш×В×T, мм | Классификация | Основание |",
        "|---|---|---|---|---|---|---|",
    ]
    for number, row in enumerate(excluded, start=1):
        lines.append(
            f"| {number} | `{row['path']}` | {row['name']} | {row['material']} | "
            f"{row['w_mm']:.1f}×{row['h_mm']:.1f}×{row['thickness_mm']:.1f} | "
            f"`{row['classification']}` | {row['reason']} |"
        )
    lines += [
        "",
        "## Что это значит",
        "",
        ("- 14 профилей — не листовой материал: их нельзя отправлять в раскрой "
        "ЛДСП и нельзя считать панелями по площади."),
        ("- 2 объекта «Короб ящика Н120» — заводская система ящиков (толщина "
        "120/104 мм — это высота короба, а не плита). Она подбирается по "
        "номинальной ширине, а не растягивается как панель."),
        ("- Ни один из 16 объектов не потерян: все сохранены в "
        "`object_inventory` с классификацией и исходными полями."),
        "",
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "BAZIS_PANEL_RECONCILIATION_72_56.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    with (out_dir / "BAZIS_PANEL_RECONCILIATION_72_56.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return {
        "objects": len(rows),
        "panels": len(rows) - len(excluded),
        "excluded": len(excluded),
        "by_classification": dict(counts),
    }


def _category_for(row: dict, catalog: list[dict]) -> tuple[str, list[dict]]:
    reason = str(row.get("reason") or "")
    source = str(row.get("source") or "")
    category = str(row.get("category") or "")
    candidates = similar_prices(source, catalog) if source else []
    if category in CATEGORY_TITLES:
        return category, candidates
    if reason == "no_exact_price_match":
        return ("price_not_mapped" if candidates else "missing_price"), candidates
    if reason in ("drawer_component_candidate", "drawer_system_candidate"):
        return "material_incompatible", candidates
    if reason in REASON_CATEGORY:
        return REASON_CATEGORY[reason], candidates
    if "цен" in reason.casefold():
        return "missing_price", candidates
    return "technology_operation", candidates


def _write_missing_report(tiers_path: Path, db_path: Path, out_dir: Path) -> dict:
    catalog = load_price_catalog(db_path)
    tiers = json.loads(tiers_path.read_text(encoding="utf-8"))
    if isinstance(tiers, dict):
        tiers = [tiers]
    baseline = tiers[0]
    positions = []
    for row in baseline.get("missing") or []:
        positions.append({**row, "origin": "missing"})
    for row in baseline.get("unverified_quantities") or []:
        positions.append({**row, "origin": "unverified"})

    keywords = sorted({
        str(row.get("source") or "").split("\\r")[0].strip()
        for row in positions if row.get("source")
    })
    references = project_estimate_refs(keywords)

    grouped: dict[str, list[dict]] = {key: [] for key in CATEGORY_TITLES}
    for row in positions:
        category, candidates = _category_for(row, catalog)
        source = str(row.get("source") or "")
        base_key = source.split("\\r")[0].strip()
        grouped[category].append({
            **row,
            "category": category,
            "candidate_prices": candidates,
            "project_estimate_refs": references.get(base_key, [])[:3],
        })

    lines = [
        "# Неподтверждённые позиции БАЗИС: разбор 53",
        "",
        (f"Источник: `{tiers_path.name}` (базовая комплектация `{baseline.get('tier')}`). "
        f"Всего неподтверждённых: **{len(positions)}** "
        f"(missing {len(baseline.get('missing') or [])} + "
        f"unverified quantities {len(baseline.get('unverified_quantities') or [])})."),
        "",
        "Классы:",
        "",
    ]
    for key, title in CATEGORY_TITLES.items():
        lines.append(f"- {title}: **{len(grouped[key])}**.")
    lines += [
        "",
        ("Правило: ни одна строка не получает нулевую цену. Если цена в прайсе "
        "есть, но сопоставление не подтверждено, показаны реальные кандидаты; "
        "повторно цена не запрашивается."),
        "",
        "## Сводка по уникальным позициям",
        "",
        "| Позиция | Класс | Причина | Вхождений |",
        "|---|---|---|---:|",
    ]
    unique = Counter(
        (str(row.get("source") or "").replace("\r", " / "),
         row.get("category"), str(row.get("reason") or ""))
        for rows in grouped.values() for row in rows
    )
    for (source, category, reason), count in sorted(unique.items()):
        lines.append(f"| {source} | `{category}` | `{reason}` | {count} |")
    lines.append("")
    for key, title in CATEGORY_TITLES.items():
        lines += [f"## {title} — {len(grouped[key])}", ""]
        if not grouped[key]:
            lines += ["Нет позиций.", ""]
            continue
        lines += [
            "| Позиция | Причина | Кол-во | Цена-кандидат (прайс) | Прошлые сметы |",
            "|---|---|---|---|---|",
        ]
        for row in grouped[key]:
            candidates = row.get("candidate_prices") or []
            candidate_text = "; ".join(
                f"{item['name']} — {item['unit_price']} ₽/{item['price_unit']} "
                f"(ID {item['id']})"
                for item in candidates[:2]
            ) or "—"
            refs = row.get("project_estimate_refs") or []
            base_key = str(row.get("source") or "").split("\\r")[0].strip()
            ref_text = "—" if _norm(base_key) in {"панель", "профиль"} else "; ".join(
                f"{ref['file']} / {ref['sheet']} ({', '.join(map(str, ref['numbers'][:3]))})"
                for ref in refs[:2]
            ) or "—"
            quantity = row.get("quantity") or "—"
            lines.append(
                f"| {str(row.get('source') or '').replace(chr(13), ' / ')} | "
                f"`{row.get('reason')}` | {quantity} | {candidate_text} | {ref_text} |"
            )
        lines.append("")

    payload = {
        "source": str(tiers_path),
        "total": len(positions),
        "groups": {key: grouped[key] for key in CATEGORY_TITLES},
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "BAZIS_MISSING_SPLIT.md").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "BAZIS_MISSING_SPLIT.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return {"total": len(positions),
            "groups": {key: len(grouped[key]) for key in CATEGORY_TITLES}}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--tiers", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    panels = _write_panel_report(args.tree, args.out_dir)
    missing = _write_missing_report(args.tiers, args.db, args.out_dir)
    print(json.dumps({"panels": panels, "missing": missing}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
