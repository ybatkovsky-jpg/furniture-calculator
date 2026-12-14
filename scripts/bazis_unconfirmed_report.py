"""Группировка оставшихся неподтверждённых позиций по артикулам и причинам."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path


def normalize(value: object) -> str:
    text = str(value or "").lower().replace("ё", "е")
    text = text.replace("\\r", " ").replace("\\n", " ")
    return " ".join(re.sub(r"[^0-9a-zа-я]+", " ", text).split())


def load_price_index(db_path: Path):
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = [dict(row) for row in connection.execute(
            "select id, name, sku, internal_id, category, unit_price, price_unit "
            "from price_items"
        )]
    finally:
        connection.close()
    by_id = {row["id"]: row for row in rows}
    by_name: dict[str, dict] = {}
    for row in rows:
        by_name.setdefault(normalize(row["name"]), row)
    return by_id, by_name


def resolve_article(item: dict, by_id: dict, by_name: dict) -> dict:
    price_item_id = item.get("price_item_id")
    row = by_id.get(price_item_id) if price_item_id is not None else None
    if row is None:
        row = by_name.get(normalize(item.get("source")))
    if row is not None:
        article = row.get("sku") or row.get("internal_id")
        return {
            "article": article,
            "article_status": "sku" if row.get("sku") else "internal_id",
            "price_item_id": row.get("id"),
            "price_name": row.get("name"),
        }
    return {
        "article": None,
        "article_status": "not_determined",
        "price_item_id": None,
        "price_name": None,
    }


def build_report(tiers_path: Path, db_path: Path) -> dict:
    tiers = json.loads(tiers_path.read_text(encoding="utf-8"))
    if isinstance(tiers, dict):
        tiers = [tiers]
    by_id, by_name = load_price_index(db_path)
    groups: dict[tuple, dict] = {}
    by_tier: dict[str, dict] = {}
    for tier in tiers:
        tier_key = str(tier.get("tier") or "")
        entries = []
        for item in tier.get("missing") or []:
            entries.append({**item, "origin": "missing"})
        for item in tier.get("unverified_quantities") or []:
            entries.append({**item, "origin": "unverified_quantity"})
        for item in tier.get("assumptions") or []:
            entries.append({**item, "origin": "assumption"})
        by_tier[tier_key] = {"total": len(entries), "origins": dict(Counter(e["origin"] for e in entries))}
        for entry in entries:
            source = str(entry.get("source") or "").replace("\r", " / ")
            reason = str(entry.get("reason") or "reason_not_provided")
            category = str(entry.get("category") or "")
            resolved = resolve_article(entry, by_id, by_name)
            article = resolved["article"] or f"нет артикула: {normalize(source)}"
            key = (article, reason, category, entry["origin"])
            group = groups.setdefault(key, {
                "article": resolved["article"],
                "article_status": resolved["article_status"],
                "price_item_id": resolved["price_item_id"],
                "price_name": resolved["price_name"],
                "source": source,
                "reason": reason,
                "category": category,
                "origin": entry["origin"],
                "count": 0,
                "tiers": set(),
                "amount_rub": 0.0,
            })
            group["count"] += 1
            group["tiers"].add(tier_key)
            if entry.get("amount_rub") is not None:
                group["amount_rub"] += float(entry["amount_rub"])
    result = []
    for group in groups.values():
        group["tiers"] = sorted(group["tiers"])
        result.append(group)
    result.sort(key=lambda row: (
        row["article"] is None, -(row["amount_rub"] or 0), row["article"] or "",
        row["reason"],
    ))
    return {"tiers": by_tier, "groups": result}


def write_report(payload: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Неподтверждённые позиции по артикулам и причинам",
        "",
        "Источник — прогон кухни после восстановления характеристик на копии БД.",
        "",
        "## По комплектациям",
        "",
        "| Комплектация | Всего | missing | unverified | assumptions |",
        "|---|---:|---:|---:|---:|",
    ]
    for tier, info in payload["tiers"].items():
        origins = info["origins"]
        lines.append(
            f"| {tier} | {info['total']} | {origins.get('missing', 0)} | "
            f"{origins.get('unverified_quantity', 0)} | {origins.get('assumption', 0)} |"
        )
    lines += [
        "",
        "## Группы по артикулу и причине",
        "",
        "| Артикул | Статус | Позиция прайса | Причина | Класс | Источник | Комплектации | Вхождений | Сумма, ₽ |",
        "|---|---|---|---|---|---|---|---:|---:|",
    ]
    for row in payload["groups"]:
        lines.append(
            f"| {row['article'] or '—'} | {row['article_status']} | "
            f"{row['price_name'] or row['source']} | `{row['reason']}` | "
            f"`{row['category']}` | {row['origin']} | "
            f"{', '.join(row['tiers'])} | {row['count']} | "
            f"{row['amount_rub']:.2f} |"
        )
    lines += [
        "",
        (
            "Позиции без артикула — это CAD-материалы/профили/корпуса без "
            "сопоставленной позиции прайса; они перечислены отдельно и не "
            "получают выдуманный артикул."
        ),
        "",
    ]
    (out_dir / "BAZIS_UNCONFIRMED_BY_ARTICLE.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    with (out_dir / "BAZIS_UNCONFIRMED_BY_ARTICLE.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "article", "article_status", "price_item_id", "price_name",
            "source", "reason", "category", "origin", "count", "tiers",
            "amount_rub",
        ])
        writer.writeheader()
        for row in payload["groups"]:
            writer.writerow({**row, "tiers": ", ".join(row["tiers"])})
    (out_dir / "BAZIS_UNCONFIRMED_BY_ARTICLE.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tiers", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    payload = build_report(args.tiers, args.db)
    write_report(payload, args.out_dir)
    print(json.dumps({
        "groups": len(payload["groups"]),
        "tiers": payload["tiers"],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
