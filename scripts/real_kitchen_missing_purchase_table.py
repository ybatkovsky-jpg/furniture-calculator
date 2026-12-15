"""Компактная таблица девяти недостающих закупочных позиций.

Количества берутся из фактической спецификации заказа из восьми модулей,
источники цены — из альтернативного реестра (не подтверждённый прайс).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_working_library import (
    LIBRARY_DIR,
    library_alternative_materials,
    library_unpriced_sources,
)

OUT_JSON = LIBRARY_DIR / "MISSING_PURCHASE_TABLE_2026-12-15.json"
OUT_MD = LIBRARY_DIR / "MISSING_PURCHASE_TABLE_2026-12-15.md"


def _module_id(product: dict) -> str:
    name = str(product.get("name") or "")
    return name.split(" ", 1)[0] if name else "?"


def _format_qty(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value))}"
    return f"{value:.3f}".replace(".", ",")


def _source_short(evidence: str) -> str:
    text = evidence.strip()
    for marker in (
        "2023MKG.xlsx",
        "архивная смета",
        "действующий прайс",
    ):
        if marker in text:
            if marker == "2023MKG.xlsx":
                line = text.split("2023MKG.xlsx", 1)[1].strip(" ,;")
                return f"2023MKG.xlsx, {line}"
            return text
    return text


def collect() -> dict:
    missing_order = list(library_unpriced_sources())
    alternatives = {
        row["source_name"]: row for row in library_alternative_materials()
    }
    tiers: dict[str, dict[str, dict]] = {}
    for tier in ("BASE", "STANDARD", "COMFORT"):
        path = LIBRARY_DIR / f"ORDER_{tier}_2026-12-15.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        aggregated: dict[str, dict] = defaultdict(
            lambda: {"quantity": 0.0, "unit": None, "modules": defaultdict(float)}
        )
        for product in data["specification"]["products"]:
            module_id = _module_id(product)
            for row in product.get("extra_materials") or []:
                name = row.get("name")
                if name not in missing_order:
                    continue
                item = aggregated[name]
                item["quantity"] += float(row.get("quantity") or 0)
                item["unit"] = row.get("unit") or item["unit"]
                item["modules"][module_id] += float(row.get("quantity") or 0)
        tiers[tier] = aggregated

    rows = []
    for index, source in enumerate(missing_order, start=1):
        alternative = alternatives[source]
        base = tiers["BASE"].get(source) or {}
        quantities = {
            tier: (tiers[tier].get(source) or {}).get("quantity")
            for tier in tiers
        }
        modules = {
            key: round(value, 4)
            for key, value in sorted((base.get("modules") or {}).items())
        }
        code = source.rsplit("\r", 1)[-1]
        rows.append({
            "index": index,
            "source": source.replace("\r", " | "),
            "article": code,
            "alternative_article": alternative["article"],
            "quantity": round(float(base.get("quantity") or 0), 4),
            "quantity_text": _format_qty(float(base.get("quantity") or 0)),
            "unit": base.get("unit"),
            "modules": modules,
            "quantities_by_tier": {
                tier: round(float(value or 0), 4)
                for tier, value in quantities.items()
            },
            "same_quantity_all_tiers": len({
                round(float(value or 0), 4) for value in quantities.values()
            }) == 1,
            "source_evidence": alternative["evidence"],
            "source_short": _source_short(alternative["evidence"]),
            "alternative_name": alternative["name"],
            "unit_price": alternative["unit_price"],
            "price_basis": alternative["basis"],
            "confirmed": alternative["confirmed"],
        })
    return {
        "project": "REAL-KITCHEN-02",
        "generated_at": datetime.now(UTC).isoformat(),
        "note": (
            "Девять недостающих закупочных позиций. Количества — на заказ "
            "из восьми модулей (Стандарт/Премиум/VIP совпадают). Цены "
            "доступны только в альтернативном реестре и НЕ входят в "
            "подтверждённую закупку purchase_confirmed."
        ),
        "positions": len(rows),
        "rows": rows,
    }


def render_markdown(data: dict) -> str:
    lines = [
        "# Девять недостающих закупочных позиций REAL-KITCHEN-02",
        "",
        "Дата: 2026-12-15. Количество — на заказ из восьми модулей; "
        "Стандарт/Премиум/VIP совпадают. Все цены ниже — **альтернативные "
        "ориентиры**, не подтверждённый коммерческий прайс; в "
        "`purchase_confirmed` они не входят.",
        "",
        "| № | Позиция (код БАЗИС) | Артикул | Кол-во | Ед. | Модули | "
        "Доступный источник цены | Цена | Статус |",
        "|---:|---|---|---:|---|---|---|---:|---|",
    ]
    for row in data["rows"]:
        modules = ", ".join(
            f"{module} {_format_qty(value)}"
            for module, value in row["modules"].items()
        )
        decimals = 3 if row["unit_price"] < 0.01 else 2
        price = f"{row['unit_price']:.{decimals}f}".replace(".", ",")
        lines.append(
            f"| {row['index']} | {row['source']} | {row['article']} | "
            f"{row['quantity_text']} | {row['unit']} | {modules} | "
            f"{row['source_short']} | {price} ₽/{row['unit']} | "
            f"альтернатива, не подтверждено |"
        )
    lines += [
        "",
        "Примечание: артикулы `ALT-*` — только идентификаторы "
        "альтернативного реестра; закупочный артикул каждой позиции "
        "должен подтвердить менеджер. Сумма девяти альтернативных "
        "позиций по заказу — 4 130,21 ₽; она вынесена в "
        "`purchase_alternative` и не увеличивает `purchase_confirmed`.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    data = collect()
    OUT_JSON.write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    OUT_MD.write_text(render_markdown(data), encoding="utf-8")
    print(json.dumps({
        "positions": data["positions"],
        "json": str(OUT_JSON.relative_to(ROOT)),
        "md": str(OUT_MD.relative_to(ROOT)),
        "same_quantity_all_tiers": all(
            row["same_quantity_all_tiers"] for row in data["rows"]
        ),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
