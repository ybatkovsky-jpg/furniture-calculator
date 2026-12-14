"""Проверка трёх комплектаций: реальные разные материалы или наценка."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.kp_variants import build_variants

MODULES = [{
    "type": "lower_base", "width_mm": 600, "height_mm": 820, "depth_mm": 560,
    "details": [
        {"width_mm": 596, "height_mm": 716, "material": "ЛДСП"},
        {"width_mm": 596, "height_mm": 100, "material": "ЛДСП"},
    ],
    "facades": [{"width_mm": 596, "height_mm": 716}],
}]


def item(i, name, price, unit="м²", brand="", thickness=16):
    return {"id": i, "name": name, "unit_price": price, "price_unit": unit,
            "brand": brand, "thickness_mm": thickness}


CATALOG = {
    "ldsp": [item(1, "ЛДСП ТОМЛЕСДРЕВ белый", 3600, "лист", "ТОМЛЕСДРЕВ"),
             item(2, "ЛДСП LAMARTY дуб", 5100, "лист", "LAMARTY"),
             item(3, "ЛДСП EGGER венге", 7200, "лист", "EGGER")],
    "edge": [item(11, "Кромка EXTRAVERT 0.4", 22, "м"),
             item(12, "Кромка EGGER 0.8", 41, "м"),
             item(13, "Кромка SUPRAMAT", 90, "м")],
    "facades": [item(21, "Фасад ПВХ 16мм", 4200, "м²"),
                item(22, "Фасад акриловые 18мм матовый", 9800, "м²"),
                item(23, "Фасад глянец металлик", 14500, "м²")],
    "hinges": [item(31, "Петля дешёвая", 90, "шт"),
               item(32, "Петля Боярд EVO", 180, "шт"),
               item(33, "Петля Blum 155", 420, "шт")],
    "drawers": [item(41, "Ящик СТАРТ", 900, "шт"),
                item(42, "Ящик AVANTECH", 2200, "шт"),
                item(43, "Ящик LEGRABOX", 4800, "шт")],
    "handles": [item(51, "Ручка торцевая", 250, "шт")],
}

for discount in (0, 10):
    print(f"=== discount={discount}% ===")
    variants = build_variants(MODULES, zone_type="Кухня", catalog=CATALOG,
                              price_book={}, discount_percent=discount)
    for v in variants:
        print(f"{v.id:8s} tier={v.tier:8s} {v.name:8s} cash={v.final_cash:10.2f} "
              f"noncash={v.final_noncash:10.2f} cost={v.cost_price:9.2f} "
              f"can_issue={v.can_issue_kp} missing={len(v.missing_prices)}")
        print(f"         {v.materials_text}")
    if len(variants) >= 2:
        a, b = variants[0], variants[-1]
        print(f"  ratio VIP/Стандарт = {b.final_cash / a.final_cash:.3f}")
        print(f"  cost ratio = {b.cost_price / a.cost_price:.3f}")
