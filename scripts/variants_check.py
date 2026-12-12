"""P2: три независимые комплектации Стандарт/Премиум/VIP.

Считает один и тот же состав через `build_variants`, проверяет, что варианты
отличаются материалами и фурнитурой, а не коэффициентом.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.services.kp_variants import build_variants

logger = logging.getLogger("variants_check")

MODULES = [
    {
        "type": "lower_base",
        "width": 800,
        "depth": 560,
        "height": 820,
        "quantity": 2,
        "facades": {"count": 2},
        "drawers": {"count": 1},
    },
    {
        "type": "upper_base",
        "width": 800,
        "depth": 320,
        "height": 720,
        "quantity": 2,
        "facades": {"count": 2},
        "drawers": {"count": 0},
    },
]


def _item(item_id: int, name: str, price: float, unit: str = "шт", **extra) -> dict:
    return {
        "id": item_id,
        "name": name,
        "unit_price": price,
        "price_unit": unit,
        "thickness_mm": extra.get("thickness_mm", 16),
        "brand": extra.get("brand"),
    }


def catalog() -> dict[str, list[dict]]:
    """Реальный базовый каталог; синтетика — только если БД недоступна."""
    try:
        from app.services.kp_variants import _catalog

        return _catalog()
    except Exception:  # noqa: BLE001 — офлайн-режим для CI
        return _synthetic_catalog()


def _synthetic_catalog() -> dict[str, list[dict]]:
    return {
        "ldsp": [
            _item(1, "ТОМЛЕСДРЕВ белый", 3600, "лист"),
            _item(2, "EGGER ЛДСП", 6650, "лист"),
            _item(3, "LAMARTY однотон", 7000, "лист"),
        ],
        "edge": [_item(4, "EXTRAVERT 0,4*19", 18, "м"), _item(5, "AGT 1*22", 80, "м")],
        "facades": [
            _item(6, "IVEGO ПВХ I категория", 3900, "м²"),
            _item(7, "ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ", 6300, "м²"),
            _item(8, "ФАСАДЫ АКРИЛОВЫЕ 18ММ ГЛЯНЕЦ МЕТАЛЛИК", 6900, "м²"),
        ],
        "hinges": [
            _item(9, "Петля EVO накладная 90°", 200),
            _item(10, "Петля Боярд EVO 90°", 310),
            _item(11, "Петля Blum накладная 110°", 550),
        ],
        "drawers": [
            _item(12, "Ящик СТАРТ h=86", 1656),
            _item(13, "Ящик Avantech You 101", 4875),
            _item(14, "Ящик LEGRABOX 144", 10445),
        ],
    }


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    variants = build_variants(MODULES, zone_type="Кухня", catalog=catalog())
    payload = {
        "variants": [
            {
                "id": variant.id,
                "tier": variant.tier,
                "name": variant.name,
                "materials": variant.materials_text,
                "cost_price": round(variant.cost_price, 2),
                "final_cash": round(variant.final_cash, 2),
            }
            for variant in variants
        ]
    }
    materials = {item["materials"] for item in payload["variants"]}
    prices = [item["final_cash"] for item in payload["variants"]]
    payload["checks"] = {
        "count": len(variants),
        "distinct_materials": len(materials) == len(variants),
        "prices_ordered": prices == sorted(prices) and prices[0] < prices[-1],
    }
    out = Path("docs/variants_check_2026-12-12.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Три независимые комплектации — 2026-12-12",
        "",
        (f"Вариантов: **{len(variants)}**; разные материалы: "
        f"**{'да' if payload['checks']['distinct_materials'] else 'нет'}**; "
        f"цены по возрастанию: **{'да' if payload['checks']['prices_ordered'] else 'нет'}**."),
        "",
        "| Вариант | Tier | Материалы | Себестоимость | Наличка |",
        "|---|---|---|---|---|",
    ]
    for item in payload["variants"]:
        lines.append(
            f"| {item['name']} | {item['tier']} | {item['materials']} | "
            f"{item['cost_price']:.2f} | {item['final_cash']:.2f} |"
        )
    out.write_text("\n".join(lines), encoding="utf-8")
    Path("temp/variants_check.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Вариантов: %s; проверки: %s", len(variants), payload["checks"])
    return 0 if all(payload["checks"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
