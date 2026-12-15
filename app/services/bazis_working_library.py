"""Адаптер рабочей библиотеки REAL-KITCHEN-02 к действующему прайсу.

Геометрия и состав берутся из повторно загруженного B3D. Цены и количества
считает существующий конвейер: PriceMatch → ``bazis_procurement`` →
``bazis_estimate`` → ``order_calc.calculate_order``. Второго расчётного
сервиса здесь нет. Цены БАЗИС-демо использованы только для идентификации
материалов и фурнитуры, но не как коммерческий прайс.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.services.bazis_spec import BazisSpec

ROOT = Path(__file__).resolve().parents[2]
LIBRARY_DIR = ROOT / "docs" / "bazis" / "working_library"
LIBRARY_PATH = LIBRARY_DIR / "library.json"

# ── PriceMatch: артикул/имя БАЗИС → позиция действующего прайса ПРО Мебель ──
# Это только соответствия идентичности. Цена всегда читается из price_items.
MATERIAL_MATCHES: tuple[dict[str, Any], ...] = (
    {
        "source_name": "ЛДСП Lamarty 16мм\rLDSP/16-Lamarty",
        "source_category": "ldsp", "source_unit": "лист", "price_item_id": 302,
        "note": "LAMARTY однотон 16 мм; формат 2800×2070 из проектного overlay",
    },
    {
        "source_name": "ЛДСП 16мм\rLDSP/16",
        "source_category": "ldsp", "source_unit": "лист", "price_item_id": 302,
        "note": "библиотечная ЛДСП 16 мм → LAMARTY однотон",
    },
    {
        "source_name": "Фасад 19мм\rF/19",
        "source_category": "facades", "source_unit": "лист", "price_item_id": 306,
        "note": "библиотечный фасад 19 мм → EVOGLOSS 18 мм; толщина 1 мм фиксируется замечанием",
    },
    {
        "source_name": "Фасад 18мм\rF/18",
        "source_category": "facades", "source_unit": "лист", "price_item_id": 306,
        "note": "библиотечный фасад 18 мм → EVOGLOSS 18 мм",
    },
    {
        "source_name": "Фасад 16мм\rF/16",
        "source_category": "facades", "source_unit": "лист", "price_item_id": 307,
        "note": "библиотечный фасад 16 мм → EVOGLOSS 16 мм",
    },
    {
        "source_name": "ЛДВП 04мм\rLDVP/04",
        "source_category": "hdf", "source_unit": "лист", "price_item_id": 305,
        "note": "ЛДВП 4 мм библиотеки → ХДФ 3 мм прайса; разница толщины 1 мм фиксируется",
    },
    {
        "source_name": "ЛДВП 03мм\rLDVP/03",
        "source_category": "hdf", "source_unit": "лист", "price_item_id": 305,
        "note": "ЛДВП 3 мм библиотеки → ХДФ 3 мм прайса; толщина совпадает",
    },
    {
        "source_name": "Стекло 05мм\rGls/05",
        "source_category": "glass", "source_unit": "м²", "price_item_id": 108,
        "note": "стекло 5 мм → Стекло (кв. м)",
    },
    {
        "source_name": "Стекло 04мм\rGls/04",
        "source_category": "glass", "source_unit": "м²", "price_item_id": 108,
        "note": "стекло 4 мм → Стекло (кв. м)",
    },
    {
        "source_name": "Кромка КОРПУС лицевая\rK04x19-S1",
        "source_category": "edge", "source_unit": "м", "price_item_id": 12,
        "note": "0,4×19 → EXTRAVERT 0,4*19; геометрия совпадает",
    },
    {
        "source_name": "Кромка КОРПУС скрытая\rK04x19-S2",
        "source_category": "edge", "source_unit": "м", "price_item_id": 12,
        "note": "0,4×19 → EXTRAVERT 0,4*19; геометрия совпадает",
    },
    {
        "source_name": "Кромка ФАСАД\rK04x19-S/F",
        "source_category": "edge", "source_unit": "м", "price_item_id": 12,
        "note": "0,4×19 → EXTRAVERT 0,4*19; проект A использовал EVO 1*22 — вариант зафиксирован",
    },
    {
        "source_name": "Евровинт 7х50\rEK-7x50",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 523,
        "note": "евровинт 7×50 → Конфирмат 7×50",
    },
    {
        "source_name": "Петля накладная\rPS0",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 124,
        "note": "библиотечная петля PS0 → Hettich накладная с доводчиком; замена Brand подтверждена проектом A",
    },
    {
        "source_name": "Ручка-скоба 96мм\rRS/96",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 493,
        "note": "ручка-скоба 96 → Ручка торцевая; функциональная замена",
    },
    {
        "source_name": "Направляющие скрытого монтажа Tandem доводчик 500",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 429,
        "note": "Tandem 500 на каждый из четырёх деревянных коробов H120; "
                "фрезеровка/сверловка под направляющие требует технолога",
    },
    {
        "source_name": "Ножка пластик Н100 с клипсой\rNPH100K",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 524,
        "note": "ножка Н100 с клипсой → Регулируемая опора",
    },
    {
        "source_name": "Ножка пластик Н100\rNPH100",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 524,
        "note": "ножка Н100 → Регулируемая опора",
    },
    {
        "source_name": "Навес регулируемый лв\rNRL",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 525,
        "note": "навес лв → Настенный подвес (регулируемый)",
    },
    {
        "source_name": "Навес регулируемый пр\rNRR",
        "source_category": "hardware", "source_unit": "шт", "price_item_id": 525,
        "note": "навес пр → Настенный подвес (регулируемый)",
    },
)
# Позиции, для которых в действующем прайсе нет подтверждённого аналога:
# FZS, S-4x25, Gv-2x20, PL-D5x9, PG-D5x9, DS, KB93, PPG108G.
# Они не получают цену БАЗИС и блокируют полный заказ.

PROFILE_SOURCES = {
    "MODUS профиль-ручка KB93 врезной, без подсветки\rKB93": "KB93",
    "Профиль 108 стеклодержатель\rPPG108G": "PPG108G",
}
HARDWARE_RULES: dict[str, dict[str, tuple[str, str, str]]] = {
    "L1": {
        "Петля накладная, чашка петли": ("Петля накладная\rPS0", "шт", "b3d_hinge_cup"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
        "Ножка пластик Н100 с клипсой NPH100K": ("Ножка пластик Н100 с клипсой\rNPH100K", "шт", "b3d_leg"),
        "Ножка пластик Н100 NPH100": ("Ножка пластик Н100\rNPH100", "шт", "b3d_leg"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Шуруп 4х25 S-4x25": ("Шуруп 4х25\rS-4x25", "шт", "b3d_screw"),
        "Гвоздь 2х20 Gv-2x20": ("Гвоздь 2х20\rGv-2x20", "шт", "b3d_nail"),
        "Полкодержатель ЛДСП PL-D5x9": ("Полкодержатель ЛДСП\rPL-D5x9", "шт", "b3d_shelf_holder"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
    },
    "U1": {
        "Петля накладная, чашка петли": ("Петля накладная\rPS0", "шт", "b3d_hinge_cup"),
        "Навес регулируемый лв NRL": ("Навес регулируемый лв\rNRL", "шт", "b3d_wall_hanger"),
        "Навес регулируемый пр NRR": ("Навес регулируемый пр\rNRR", "шт", "b3d_wall_hanger"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Полкодержатель стекло PG-D5x9": ("Полкодержатель стекло\rPG-D5x9", "шт", "b3d_glass_holder"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
    },
    "L2": {
        "Ножка пластик Н100 с клипсой NPH100K": ("Ножка пластик Н100 с клипсой\rNPH100K", "шт", "b3d_leg"),
        "Ножка пластик Н100 NPH100": ("Ножка пластик Н100\rNPH100", "шт", "b3d_leg"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Шуруп 4х25 S-4x25": ("Шуруп 4х25\rS-4x25", "шт", "b3d_screw"),
        "Гвоздь 2х20 Gv-2x20": ("Гвоздь 2х20\rGv-2x20", "шт", "b3d_nail"),
        "Полкодержатель ЛДСП PL-D5x9": ("Полкодержатель ЛДСП\rPL-D5x9", "шт", "b3d_shelf_holder"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
    },
    "L3": {
        "Ножка пластик Н100 с клипсой NPH100K": ("Ножка пластик Н100 с клипсой\rNPH100K", "шт", "b3d_leg"),
        "Ножка пластик Н100 NPH100": ("Ножка пластик Н100\rNPH100", "шт", "b3d_leg"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Шуруп 4х25 S-4x25": ("Шуруп 4х25\rS-4x25", "шт", "b3d_screw"),
        "Гвоздь 2х20 Gv-2x20": ("Гвоздь 2х20\rGv-2x20", "шт", "b3d_nail"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
    },
    "L4": {
        "Ножка пластик Н100 с клипсой NPH100K": ("Ножка пластик Н100 с клипсой\rNPH100K", "шт", "b3d_leg"),
        "Ножка пластик Н100 NPH100": ("Ножка пластик Н100\rNPH100", "шт", "b3d_leg"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
        "Петля накладная, чашка петли": ("Петля накладная\rPS0", "шт", "b3d_hinge_cup"),
        "Уголок UCZMF": ("Уголок\rUCZMF", "шт", "b3d_angle"),
    },
    "U2": {
        "Петля накладная, чашка петли": ("Петля накладная\rPS0", "шт", "b3d_hinge_cup"),
        "Навес регулируемый лв NRL": ("Навес регулируемый лв\rNRL", "шт", "b3d_wall_hanger"),
        "Навес регулируемый пр NRR": ("Навес регулируемый пр\rNRR", "шт", "b3d_wall_hanger"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Полкодержатель стекло PG-D5x9": ("Полкодержатель стекло\rPG-D5x9", "шт", "b3d_glass_holder"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
    },
    "U3": {
        "Петля накладная, чашка петли": ("Петля накладная\rPS0", "шт", "b3d_hinge_cup"),
        "Навес регулируемый лв NRL": ("Навес регулируемый лв\rNRL", "шт", "b3d_wall_hanger"),
        "Навес регулируемый пр NRR": ("Навес регулируемый пр\rNRR", "шт", "b3d_wall_hanger"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Полкодержатель ЛДСП PL-D5x9": ("Полкодержатель ЛДСП\rPL-D5x9", "шт", "b3d_shelf_holder"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
    },
    "T1": {
        "Петля накладная, чашка петли": ("Петля накладная\rPS0", "шт", "b3d_hinge_cup"),
        "Евровинт 7х50 EK-7x50": ("Евровинт 7х50\rEK-7x50", "шт", "b3d_euro_screw"),
        "Фиксатор задней стенки FZS": ("Фиксатор задней стенки\rFZS", "шт", "b3d_back_clip"),
        "Полкодержатель ЛДСП PL-D5x9": ("Полкодержатель ЛДСП\rPL-D5x9", "шт", "b3d_shelf_holder"),
        "Демпфер силиконовый DS": ("Демпфер силиконовый\rDS", "шт", "b3d_damper"),
        "Ручка-скоба 96мм RS/96": ("Ручка-скоба 96мм\rRS/96", "шт", "b3d_handle"),
        "Ножка пластик Н100 с клипсой NPH100K": ("Ножка пластик Н100 с клипсой\rNPH100K", "шт", "b3d_leg"),
        "Ножка пластик Н100 NPH100": ("Ножка пластик Н100\rNPH100", "шт", "b3d_leg"),
    },
}
IGNORED_HARDWARE = {
    "Линия стыка", "Габаритная рамка", "3x2", "5", "5x34", "8",
    "35x12", "5x9", "Петля накладная, ответная планка",
    "Петля накладная, плечо петли", "Петля накладная, поворот",
    "Плечо петли", "Поворот",
}


def _norm(value: Any) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())


TIER_HINGE = {
    "base": (
        109, "Петля Боярд EVO 90°",
        "базовая комплектация: петля PS0 → Боярд EVO 90°",
    ),
    "standard": (
        112, "Петля Боярд EVO 155°",
        "средняя комплектация: петля PS0 → Боярд EVO 155°",
    ),
    "comfort": (
        361, "Петля Блюм 155°",
        "старшая комплектация: петля PS0 → Блюм 155°",
    ),
}


TIER_BODY_ITEM = {
    "base": (302, "LAMARTY однотон 16 мм; формат 2800×2070"),
    "standard": (303, ("LAMARTY текстуры 16 мм; формат 2800×2070, "
                      "рисунок не поворачивать")),
    "comfort": (1, "EGGER ЛДСП 16 мм; формат 2750×1830"),
}

# Фасад 19 мм в библиотечной конструкции не перестроен в 18 мм: для него
# оставляем совместимую по принятому проекту плёнку EVOGLOSS 18 мм.
# Фасады 18 мм различаются по ступеням; фасады 16 мм остаются EVOGLOSS 16 мм.
TIER_FACADE_ITEM = {
    "base": {"F/19": 306, "F/18": 306, "F/16": 307},
    "standard": {"F/19": 306, "F/18": 346, "F/16": 307},
    "comfort": {"F/19": 306, "F/18": 344, "F/16": 307},
}

TIER_EDGE_ITEM = {
    "base": (12, "EXTRAVERT 0,4×19"),
    "standard": (8, "EGGER 0,4×19"),
    "comfort": (8, "EGGER 0,4×19"),
}

# ── Альтернативные материалы: НЕ подтверждённый коммерческий прайс ─────────
# Это закрытие девяти библиотечных источников доказательствами из архива и
# справочника БАЗИС. В подтверждённую закупку не попадают; используются только
# в отдельном альтернативном расчёте с явной пометкой источника.
LIBRARY_ALTERNATIVE_MATERIALS: tuple[dict[str, Any], ...] = (
    {
        "source_name": "Фиксатор задней стенки\rFZS",
        "id": 91001, "article": "ALT-FZS",
        "name": "Фиксатор задней стенки — справочная цена БАЗИС",
        "unit": "шт", "unit_price": 3.1,
        "evidence": "2023MKG.xlsx, лист Sheet1, строка 4108: FZS 3.1",
        "basis": "bazis_material_reference", "confirmed": False,
    },
    {
        "source_name": "Шуруп 4х25\rS-4x25",
        "id": 91002, "article": "ALT-S-4x25",
        "name": "Шуруп 4х25 — справочная цена БАЗИС",
        "unit": "шт", "unit_price": 0.2,
        "evidence": "2023MKG.xlsx, лист Sheet1, строка 2180: S-4x25 0.2",
        "basis": "bazis_material_reference", "confirmed": False,
    },
    {
        "source_name": "Гвоздь 2х20\rGv-2x20",
        "id": 91003, "article": "ALT-Gv-2x20",
        "name": "Гвоздь 2х20 — справочная цена БАЗИС",
        "unit": "шт", "unit_price": 0.001,
        "evidence": "2023MKG.xlsx, лист Sheet1, строка 2159: Gv-2x20 0.001",
        "basis": "bazis_material_reference", "confirmed": False,
    },
    {
        "source_name": "Полкодержатель ЛДСП\rPL-D5x9",
        "id": 91004, "article": "ALT-PL-D5x9",
        "name": "Полкодержатель ЛДСП — справочная цена БАЗИС",
        "unit": "шт", "unit_price": 0.36,
        "evidence": "2023MKG.xlsx, лист Sheet1, строка 2175: PL-D5x9 0.36",
        "basis": "bazis_material_reference", "confirmed": False,
    },
    {
        "source_name": "Полкодержатель стекло\rPG-D5x9",
        "id": 91005, "article": "ALT-PG-D5x9",
        "name": "Полкодержатель стекло — справочная цена БАЗИС",
        "unit": "шт", "unit_price": 3.0,
        "evidence": "2023MKG.xlsx, лист Sheet1, строка 2178: PG-D5x9 3.0",
        "basis": "bazis_material_reference", "confirmed": False,
    },
    {
        "source_name": "Демпфер силиконовый\rDS",
        "id": 91006, "article": "ALT-DS",
        "name": "Демпфер силиконовый — справочная цена БАЗИС",
        "unit": "шт", "unit_price": 1.0,
        "evidence": "2023MKG.xlsx, лист Sheet1, строка 4102: DS 1.0",
        "basis": "bazis_material_reference", "confirmed": False,
    },
    {
        "source_name": "MODUS профиль-ручка KB93 врезной, без подсветки\rKB93",
        "id": 91007, "article": "ALT-KB93",
        "name": "GOLA профиль горизонтальный 3 м (C,L) — пересчёт на метр",
        "unit": "м", "unit_price": 3550.0 / 3.0,
        "evidence": (
            "архивная смета 29.06, строка 299: GOLA горизонтальный 3 м — 3550; "
            "действующий прайс CAT-00478 — 3550/шт; пересчёт 3550/3"
        ),
        "basis": "archive_and_current_price_conversion", "confirmed": False,
        "conversion": "3 м = 1 шт",
    },
    {
        "source_name": "Профиль 108 стеклодержатель\rPPG108G",
        "id": 91008, "article": "ALT-PPG108G",
        "name": "Фасадный рамочный профиль Ф 1-17 (RF 08), 3 м — на метр",
        "unit": "м", "unit_price": 1500.0 / 3.0,
        "evidence": (
            "архивная смета «Расчет кухни с корректировками 29.06», строка 308: "
            "Фасадный рамочный профиль Ф 1-17 (RF 08), 3 м — 1500"
        ),
        "basis": "archive_estimate_conversion", "confirmed": False,
        "conversion": "3 м = 1 шт",
    },
    {
        "source_name": "Уголок\rUCZMF",
        "id": 91009, "article": "ALT-UCZMF",
        "name": "Комплект уголков для цоколя — на один уголок",
        "unit": "шт", "unit_price": 250.0 / 4.0,
        "evidence": (
            "архивная смета 29.06, строка 302: комплект уголков для цоколя — 250; "
            "L4 содержит 4 уголка; принято 250/4"
        ),
        "basis": "archive_estimate_conversion", "confirmed": False,
        "conversion": "4 уголка = 1 комплект",
    },
)


def library_alternative_materials() -> list[dict]:
    return [dict(row) for row in LIBRARY_ALTERNATIVE_MATERIALS]


def library_alternative_price_items() -> list[dict]:
    """Синтетические позиции только для альтернативного расчёта."""
    items = []
    for row in LIBRARY_ALTERNATIVE_MATERIALS:
        items.append({
            "id": row["id"], "internal_id": row["article"],
            "sku": row["article"], "manufacturer_sku": None,
            "supplier_sku": None, "article": row["article"],
            "name": row["name"], "category": "Альтернатива",
            "brand": "архив/справочник БАЗИС",
            "unit_price": row["unit_price"], "price_unit": row["unit"],
            "purchase_unit": None, "calculation_unit": None,
            "unit_conversion": None, "thickness_mm": None,
            "sheet_width_mm": None, "sheet_height_mm": None,
            "grain_direction": "нет",
            "metadata_json": {
                "alternative": True, "basis": row["basis"],
                "evidence": row["evidence"], "confirmed": False,
            },
            "price_source": row["evidence"], "price_date": None,
            "updated_at": None, "confirmation_status": "alternative",
            "is_active": 1, "requires_manual_price": 0,
        })
    return items


def library_alternative_matches() -> list[dict]:
    """Соответствия для альтернативного расчёта.

    ``grade=confirmed`` нужен механизму провижининга, но ``confirmed_by``
    явно начинается с ``alternative_evidence:``; эти строки никогда не
    попадают в подтверждённый сценарий.
    """
    return [
        {
            "source_name": row["source_name"], "source_category": "hardware",
            "source_unit": row["unit"], "price_item_id": row["id"],
            "grade": "confirmed",
            "confirmed_by": "alternative_evidence:REAL-KITCHEN-02",
            "note": row["evidence"], "spec_basis": "alternative_material",
            "match_kind": "alternative",
        }
        for row in LIBRARY_ALTERNATIVE_MATERIALS
    ]


def library_catalog_with_alternatives(
    catalog: dict[str, list[dict]],
) -> dict[str, list[dict]]:
    result = {key: list(value) for key, value in (catalog or {}).items()}
    result["alternative"] = library_alternative_price_items()
    return result


def library_price_matches(tier_key: str = "base") -> list[dict]:
    """Подтверждённые PriceMatch для библиотечных источников."""
    matches = []
    tier_key = tier_key if tier_key in TIER_HINGE else "base"
    hinge_id, _hinge_name, hinge_note = TIER_HINGE.get(
        tier_key, TIER_HINGE["base"]
    )
    body_id, body_note = TIER_BODY_ITEM[tier_key]
    edge_id, edge_note = TIER_EDGE_ITEM[tier_key]
    for original in MATERIAL_MATCHES:
        row = dict(original)
        if row["source_name"] == "Петля накладная\rPS0":
            row.update({
                "price_item_id": hinge_id,
                "note": hinge_note,
            })
        elif row["source_category"] == "ldsp" and row["source_name"] in {
            "ЛДСП Lamarty 16мм\rLDSP/16-Lamarty",
            "ЛДСП 16мм\rLDSP/16",
        }:
            row.update({
                "price_item_id": body_id,
                "note": f"комплектация {tier_key}: {body_note}",
                "spec_basis": "tier_material",
            })
        elif row["source_category"] == "facades":
            facade_code = "F/16" if "16" in row["source_name"] else (
                "F/19" if "19" in row["source_name"] else "F/18"
            )
            facade_id = TIER_FACADE_ITEM[tier_key][facade_code]
            row.update({
                "price_item_id": facade_id,
                "note": (
                    f"комплектация {tier_key}: {facade_code} → "
                    f"позиция {facade_id}; толщина 18/16 мм проверяется отдельно"
                ),
                "spec_basis": "tier_material",
            })
        elif row["source_category"] == "edge":
            row.update({
                "price_item_id": edge_id,
                "note": f"комплектация {tier_key}: {edge_note}; "
                        f"геометрия 0,4×19 совпадает",
                "spec_basis": "tier_material",
            })
        matches.append({
            **row, "grade": "confirmed",
            "confirmed_by": "commercial_price:REAL-KITCHEN-02",
            "spec_basis": (
                "alternative_substitution"
                if "замена" in row["note"]
                or "→ EVOGLOSS 18" in row["note"]
                or "разница толщины" in row["note"]
                else row.get("spec_basis", "price_match")
            ),
        })
    return matches


def library_unpriced_sources() -> list[str]:
    """Позиции библиотеки, для которых нет подтверждённого коммерческого аналога."""
    matched = {_norm(row["source_name"]) for row in MATERIAL_MATCHES}
    result = []
    if _norm("Фиксатор задней стенки\rFZS") not in matched:
        result.extend([
            "Фиксатор задней стенки\rFZS", "Шуруп 4х25\rS-4x25",
            "Гвоздь 2х20\rGv-2x20", "Полкодержатель ЛДСП\rPL-D5x9",
            "Полкодержатель стекло\rPG-D5x9", "Демпфер силиконовый\rDS",
            "MODUS профиль-ручка KB93 врезной, без подсветки\rKB93",
            "Профиль 108 стеклодержатель\rPPG108G",
            "Уголок\rUCZMF",
        ])
    return result


def _edge_dimensions(name: str) -> tuple[float, float]:
    match = re.search(r"K(\d+)x(\d+)", name, re.IGNORECASE)
    if not match:
        return 0.0, 0.0
    return float(match.group(2)), int(match.group(1)) / 10.0


def _hardware_rows(
    module_id: str, leaves: list[dict]
) -> list[dict]:
    counts = Counter(_norm(item.get("name")) for item in leaves)
    rows = []
    for leaf_name, (source_name, unit, basis) in HARDWARE_RULES.get(
        module_id, {}
    ).items():
        quantity = counts.get(leaf_name, 0)
        if not quantity:
            continue
        rows.append({
            "name": source_name,
            "code": source_name.rsplit("\r", 1)[-1] if "\r" in source_name else None,
            "quantity": quantity,
            "unit": unit,
            "price": None,
            "object_count": quantity,
            "purchase_verified": True,
            "quantity_verified": True,
            "quantity_status": "verified",
            "quantity_basis": basis,
            "cad_source": module_id,
        })
    return rows


def library_tree_to_spec(tree: dict, module_id: str) -> BazisSpec:
    """Преобразовать фактическое дерево B3D в существующий BazisSpec."""
    panels = []
    extra_materials = []
    profile_lengths: dict[str, float] = defaultdict(float)
    for index, panel in enumerate(tree.get("panels") or []):
        material = str(panel.get("material") or "")
        if material in PROFILE_SOURCES:
            profile_lengths[material] += float(panel.get("t") or 0) / 1000.0
            continue
        w = panel.get("w")
        h = panel.get("h")
        t = panel.get("t")
        if w is None or h is None or t is None:
            continue
        contour = panel.get("contour") or []
        edges = []
        for butt in panel.get("butts") or []:
            elem = butt.get("elem")
            length = None
            if isinstance(elem, int) and 0 <= elem < len(contour):
                length = float(contour[elem] or 0.0)
            edge_name = str(butt.get("material") or "")
            width, thickness = _edge_dimensions(edge_name)
            edges.append({
                "side": elem, "name": edge_name, "code": None,
                "length_mm": length, "width_mm": width,
                "thickness_mm": thickness,
                "nominal_from_code": {
                    "width_mm": width, "thickness_mm": thickness,
                },
                "sign": butt.get("sign"),
                "size_source": "nominal_code",
                "source": deepcopy(butt),
            })
        holes = panel.get("holes") if "holes" in panel else None
        panels.append({
            "type": "Панель",
            "name": str(panel.get("name") or f"{module_id}-panel-{index}"),
            "code": None,
            "part_code": None,
            "source_path": f"{module_id}.{index}",
            "source_index": index,
            "material": material,
            "length_mm": float(w),
            "width_mm": float(h),
            "thickness_mm": float(t),
            "quantity": 1,
            "edges": edges,
            "holes": deepcopy(holes),
            "contour": deepcopy(contour),
            "texture_orientation": panel.get("texture_orientation"),
            "extra_materials": [],
            "variant_material": None,
            "operations": [],
            "purchase_verified": True,
            "library_module": module_id,
        })
    for material, length in sorted(profile_lengths.items()):
        extra_materials.append({
            "name": material,
            "code": PROFILE_SOURCES[material],
            "quantity": round(length, 4),
            "unit": "м",
            "price": None,
            "object_count": 0,
            "purchase_verified": True,
            "quantity_verified": True,
            "quantity_status": "verified",
            "quantity_basis": "b3d_extrusion_length_mm",
            "cad_source": module_id,
        })
    extra_materials.extend(_hardware_rows(module_id, tree.get("leaves") or []))
    if module_id == "L3":
        extra_materials.append({
            "name": "Направляющие скрытого монтажа Tandem доводчик 500",
            "code": "TANDEM500",
            "quantity": 4,
            "unit": "шт",
            "price": None,
            "object_count": 0,
            "purchase_verified": True,
            "quantity_verified": True,
            "quantity_status": "verified",
            "quantity_basis": "four_drawer_boxes_one_tandem_set_each",
            "cad_source": "L3",
            "note": "Расчётное количество: 4 короба × 1 комплект Tandem 500; "
                    "фрезеровка/сверловка под направляющие не смоделирована.",
        })
    product = {
        "name": f"{module_id} — библиотечная конструкция",
        "article": module_id,
        "position": None,
        "quantity": 1,
        "panels": panels,
        "extra_materials": extra_materials,
        "operations": [],
        "object_inventory": [],
        "other_objects": [],
    }
    return BazisSpec(
        project={
            "name": f"REAL-KITCHEN-02 {module_id}",
            "number": f"REAL-KITCHEN-02:{module_id}",
            "version": "working-library-v1",
            "source_format": "bazis_b3d_tree",
        },
        products=[product],
        warnings=[],
    )


def evaluate_library_spec(
    spec: BazisSpec,
    *,
    catalog: dict[str, list[dict]],
    policy: Any,
    tier_key: str = "base",
    matches: list[dict] | None = None,
    job_id: str = "working-library",
) -> dict:
    """Рассчитать библиотечную спецификацию существующим финансовым ядром."""
    from app.services.bazis_tier_estimate import tier_estimate

    return tier_estimate(
        spec,
        tier_key=tier_key,
        catalog=catalog,
        policy=policy,
        matches=matches if matches is not None else library_price_matches(tier_key),
        hardware_counts={},
        job_id=job_id,
        verified_library=True,
    )


def combined_library_spec(
    trees: dict[str, dict],
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    tier_key: str = "base",
    job_id: str = "working-library-order",
    matches: list[dict] | None = None,
) -> dict:
    """Единая спецификация заказа из всех модулей: общий раскрой и счёт."""
    products = []
    for module_id, tree in trees.items():
        spec = library_tree_to_spec(tree, module_id)
        products.extend(deepcopy(spec.products))
    combined = BazisSpec(
        project={
            "name": "REAL-KITCHEN-02 — рабочая библиотека",
            "number": "REAL-KITCHEN-02:LIBRARY",
            "version": "working-library-v1",
            "source_format": "bazis_b3d_tree",
        },
        products=products,
        warnings=[],
    )
    result = evaluate_library_spec(
        combined,
        catalog=catalog,
        policy=policy,
        tier_key=tier_key,
        matches=(
            matches if matches is not None else library_price_matches(tier_key)
        ),
        job_id=job_id,
    )
    result["specification"] = {
        "project": deepcopy(combined.project),
        "products": deepcopy(combined.products),
    }
    return result


def canonical_json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=1)


def load_library(path: Path | None = None) -> dict:
    target = path or LIBRARY_PATH
    if not target.is_file():
        return {"schema_version": 1, "constructions": [], "journal": []}
    return json.loads(target.read_text(encoding="utf-8"))


def save_library(library: dict, path: Path | None = None) -> None:
    target = path or LIBRARY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(library, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def append_journal(
    library: dict,
    *,
    action: str,
    construction_id: str | None = None,
    version: int | None = None,
    actor: dict | None = None,
    details: dict | None = None,
) -> dict:
    entry = {
        "action": action,
        "construction_id": construction_id,
        "version": version,
        "actor": actor or {"type": "automation", "id": "working-library"},
        "details": details or {},
        "at": (details or {}).get("at"),
    }
    library.setdefault("journal", []).append(entry)
    return entry


def record_approval(
    library: dict,
    construction_id: str,
    *,
    version: int,
    role: str,
    identity: dict,
    evidence: str,
    b3d_sha256: str,
    spec_sha256: str | None = None,
    version_hash: str | None = None,
) -> dict:
    """Записать подтверждение только для авторизованной роли и версии."""
    if role not in {"manager", "technologist"}:
        raise ValueError("роль должна быть manager или technologist")
    if not identity.get("authorized") or not identity.get("id"):
        raise PermissionError("нужна авторизованная личность")
    if identity.get("role") != role:
        raise PermissionError("роль пользователя не совпадает с ролью подтверждения")
    if not evidence:
        raise ValueError("нужно evidence")
    constructions = library.setdefault("constructions", [])
    record = next(
        (item for item in constructions if item.get("id") == construction_id),
        None,
    )
    if record is None:
        raise KeyError(construction_id)
    if int(record.get("version") or 0) != int(version):
        raise ValueError("версия конструкции устарела")
    if str(record.get("b3d_sha256") or "") != b3d_sha256:
        raise ValueError("B3D не совпадает с принятой версией")
    if spec_sha256 and str(record.get("spec_sha256") or "") != spec_sha256:
        raise ValueError("спецификация не совпадает с принятой версией")
    if version_hash and str(record.get("version_hash") or "") != version_hash:
        raise ValueError("хеш версии не совпадает с ожидаемым")
    if record.get("blocking_remarks"):
        raise ValueError("есть блокирующие технологические замечания")
    approvals = record.setdefault("approvals", {})
    if role in approvals:
        raise ValueError("эта роль уже подтвердила версию")
    approvals[role] = {
        "user_id": identity["id"],
        "role": role,
        "at": identity.get("at"),
        "version": version,
        "b3d_sha256": b3d_sha256,
        "spec_sha256": spec_sha256,
        "evidence": evidence,
    }
    record.setdefault("journal", []).append({
        "action": "approval",
        "role": role,
        "user_id": identity["id"],
        "version": version,
        "b3d_sha256": b3d_sha256,
        "spec_sha256": spec_sha256,
        "evidence": evidence,
        "at": identity.get("at"),
    })
    complete = {"manager", "technologist"} <= set(approvals)
    record["approval_status"] = "approved" if complete else "pending"
    record["status"] = "approved" if complete else (
        record.get("status") or "technologically_verified"
    )
    return record


def hash_sha256(payload: Any) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


__all__ = [
    "LIBRARY_DIR",
    "LIBRARY_PATH",
    "append_journal",
    "canonical_json",
    "combined_library_spec",
    "evaluate_library_spec",
    "hash_sha256",
    "library_alternative_matches",
    "library_alternative_materials",
    "library_alternative_price_items",
    "library_catalog_with_alternatives",
    "library_price_matches",
    "library_tree_to_spec",
    "library_unpriced_sources",
    "load_library",
    "record_approval",
    "save_library",
]
