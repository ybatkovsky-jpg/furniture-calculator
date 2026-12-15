"""Материальные идентичности REAL-KITCHEN-02 и подтверждённые PriceMatch.

Слой разделяет три сущности, которые раньше смешивались:

* дизайнерский материал PRO100 (``Цвета\\NCS\\S2005-R10B``);
* конструктивный материал/назначение (``ЛДСП 16 мм``, ``МДФ 18 мм``);
* закупочный артикул действующего прайса (позиция ``price_items.id``).

Характеристики из прошлых смет/КП вынесены в проектную копию каталога и
подтверждены ссылками. Рабочая БД не изменяется: подмена характеристик
идёт только в этом снимке с явным источником.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from app.services.price_source import open_readonly, table_columns
from app.services.variant_catalog import (
    _make_entry,
    load_catalog,
)

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "furniture.db"

MATERIAL_NCS = r"Цвета\NCS\S2005-R10B"
MATERIAL_KRONOSPAN = (
    r"ЛДСП\Kronospan\Kolekcja Global 20-21\5500 SU Wiąz Szlachetny"
)

# ID позиций действующего прайса, нужные контуру A.
EXTRA_ITEM_IDS = (
    1, 8, 302, 303, 305, 306, 307, 308, 344, 346,
    12, 13, 34, 108, 124, 366, 429, 478, 493, 523, 524, 525,
)
ROLE_BY_CATEGORY = {
    "ЛДСП": "ldsp",
    "Кромка": "edge",
    "Фасады": "facades",
    "МДФ плиты": "facades",
    "МДФ": "facades",
    "ЭФТРИ ПВХ": "facades",
    "Алюминиевый фасад": "facades",
    "ХДФ": "hdf",
    "Стекло": "glass",
    "Петли": "hinges",
    "Ящики": "drawers",
    "Ручки": "handles",
    "GOLA": "accessories",
    "Крепёж": "accessories",
    "Подъёмники": "accessories",
    "Комплектующие": "accessories",
}

# Характеристики, подтверждённые прошлыми сметами/КП/решениями собственника.
CHARACTERISTIC_OVERLAY: dict[int, dict[str, Any]] = {
    1: {  # EGGER ЛДСП
        "thickness_mm": 16.0,
        "sheet_width_mm": 2750,
        "sheet_height_mm": 1830,
        "grain_direction": "вдоль",
        "project_characteristics_source": (
            "решение собственника 17.11: формат EGGER 2750×1830; "
            "толщина 16 мм по проектному ЛДСП; рисунок не поворачивать"
        ),
    },
302: {  # LAMARTY однотон
        "thickness_mm": 16.0,
        "sheet_width_mm": 2800,
        "sheet_height_mm": 2070,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "КП 29.06: корпус ЛДСП 16 мм Lamarty; "
            "решение собственника 17.11: LAMARTY 2800×2070"
        ),
    },
    303: {  # LAMARTY текстуры
        "thickness_mm": 16.0,
        "sheet_width_mm": 2800,
        "sheet_height_mm": 2070,
        "grain_direction": "вдоль",
        "project_characteristics_source": (
            "LAMARTY текстуры 16 мм; формат 2800×2070 по решению "
            "собственника 17.11; текстурный рисунок не поворачивать"
        ),
    },
    306: {  # EVOGLOSS 18мм
        "thickness_mm": 18.0,
        "sheet_width_mm": 2800,
        "sheet_height_mm": 1220,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "КП 29.06: фасады МДФ Evogloss P101 Bianco; "
            "смета 29.06, строка 29: EVOGLOSS 18мм 2800*1220"
        ),
    },
    307: {  # EVOGLOSS 16мм (библиотечные фасады 16 мм)
        "thickness_mm": 16.0,
        "sheet_width_mm": 2800,
        "sheet_height_mm": 1220,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "действующий прайс: EVOGLOSS 16мм; "
            "смета 29.06: лист EVOGLOSS 2800*1220"
        ),
    },
    344: {  # ФАСАДЫ АКРИЛОВЫЕ 18ММ ГЛЯНЕЦ
        "thickness_mm": 18.0,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "прайс: ФАСАДЫ АКРИЛОВЫЕ 18ММ ГЛЯНЕЦ; цена за м²; "
            "толщина 18 мм из наименования"
        ),
    },
    346: {  # ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ
        "thickness_mm": 18.0,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "прайс: ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ; цена за м²; "
            "толщина 18 мм из наименования"
        ),
    },
    305: {  # ХДФ
        "thickness_mm": 3.0,
        "sheet_width_mm": 2800,
        "sheet_height_mm": 2070,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "PRO100: ДВП/задняя стенка 3 мм; смета 29.06: ЛХДФ/ХДФ; "
            "scripts/real_kitchen_audit.py: лист ХДФ 2800×2070"
        ),
    },
    108: {  # Стекло (кв. м)
        "sheet_width_mm": 2000,
        "sheet_height_mm": 3300,
        "grain_direction": "нет",
        "project_characteristics_source": (
            "стандартный лист стекла 2000×3300; цена прайса за м²"
        ),
    },
}


def _load_items_by_id(db_path: Path, item_ids: tuple[int, ...]) -> list[tuple[str, dict]]:
    connection = open_readonly(db_path)
    try:
        columns = table_columns(connection, "price_items")
        placeholders = ",".join("?" for _ in item_ids)
        rows = connection.execute(
            f"select * from price_items where id in ({placeholders})",
            item_ids,
        ).fetchall()
    finally:
        connection.close()
    result: list[tuple[str, dict]] = []
    for row in rows:
        # sqlite3.Row итерируется по значениям, а не по именам колонок.
        data = {
            key: row[key] for key in row.keys()  # noqa: SIM118
            if key in columns
        }
        category = str(data.get("category") or "")
        role = ROLE_BY_CATEGORY.get(category, "accessories")
        if data.get("is_active") != 1:
            # Архивные позиции не должны попадать в действующий каталог.
            continue
        entry = _make_entry(data, role)
        result.append((role, entry.as_dict()))
    return result


def load_project_catalog(
    db_path: str | Path | None = None,
    *,
    extra_ids: tuple[int, ...] = EXTRA_ITEM_IDS,
) -> dict[str, list[dict]]:
    """Действующий прайс + подтверждённые проектные характеристики/роли."""
    path = Path(db_path) if db_path is not None else DB_PATH
    catalog = load_catalog(path)
    catalog.setdefault("hdf", [])
    catalog.setdefault("accessories", [])
    known = {
        (role, int(row.get("id") or 0))
        for role, rows in catalog.items() for row in rows
    }
    for role, row in _load_items_by_id(path, tuple(extra_ids)):
        key = (role, int(row.get("id") or 0))
        if key not in known:
            catalog.setdefault(role, []).append(row)
            known.add(key)
    for rows in catalog.values():
        for row in rows:
            overlay = CHARACTERISTIC_OVERLAY.get(int(row.get("id") or 0))
            if overlay:
                row.update(deepcopy(overlay))
    return catalog


def _row_by_id(catalog: dict[str, list[dict]], item_id: int) -> dict | None:
    for rows in (catalog or {}).values():
        for row in rows or []:
            if int(row.get("id") or 0) == int(item_id):
                return row
    return None


def _identity(
    identity_id: str,
    design_material: str,
    role: str,
    design_thickness_mm: float | None,
    constructive_material: str,
    item_id: int | None,
    catalog: dict[str, list[dict]],
    evidence: list[str],
    *,
    status: str | None = None,
    note: str = "",
    constructive_thickness_mm: float | None = None,
    source_unit: str | None = None,
    component_names: list[str] | None = None,
    spec_basis: str = "original",
) -> dict:
    row = _row_by_id(catalog, item_id) if item_id is not None else None
    if item_id is not None and row is None:
        status = "missing_in_catalog"
    if row is None:
        status = status or "missing_price"
    return {
        "id": identity_id,
        "design_material": design_material,
        "design_thickness_mm": design_thickness_mm,
        "role": role,
        "constructive_material": constructive_material,
        "constructive_thickness_mm": (
            constructive_thickness_mm if constructive_thickness_mm is not None
            else design_thickness_mm
        ),
        "procurement_article": (
            row.get("article") or row.get("sku") or row.get("internal_id")
            if row else None
        ),
        "supplier_name": row.get("name") if row else None,
        "price_item_id": item_id if row else None,
        "unit_price": row.get("unit_price") if row else None,
        "unit": row.get("price_unit") if row else None,
        "source_unit": source_unit or (
            row.get("price_unit") if row else None
        ),
        "characteristics": {
            key: row.get(key) for key in (
                "thickness_mm", "sheet_width_mm", "sheet_height_mm",
                "grain_direction", "unit_price", "price_unit", "category",
                "project_characteristics_source",
            )
        } if row else {},
        "evidence": evidence,
        "status": status or "confirmed",
        "note": note,
        "component_names": list(component_names or []),
        "spec_basis": spec_basis,
    }


def build_material_identities(
    catalog: dict[str, list[dict]] | None = None,
    *,
    db_path: str | Path | None = None,
) -> dict:
    catalog = catalog if catalog is not None else load_project_catalog(db_path)
    identities = [
        _identity(
            "mat:ncs:ldsp16", MATERIAL_NCS, "ldsp", 16,
            "ЛДСП 16 мм, LAMARTY однотон, белый", 302, catalog,
            [
                "КП 29.06: корпус ЛДСП 16 мм Lamarty, цвет белый",
                "смета 29.06, строка 8: LAMARTY однотон 5100 / лист",
                "решение собственника 17.11: формат LAMARTY 2800×2070",
                "действующий прайс: CAT-00302 LAMARTY однотон 5100 / лист",
            ],
            source_unit="лист",
        ),
        _identity(
            "mat:ncs:facade19", MATERIAL_NCS, "facades", 19,
            "МДФ 18 мм, EVOGLOSS P101 Bianco (плёнка)", 306, catalog,
            [
                "КП 29.06: фасады и видимые боковины МДФ Evogloss P101 Bianco",
                "смета 29.06, строка 29: EVOGLOSS 18мм (2800*1220мм), 6830",
                "действующий прайс: CAT-00306 EVOGLOSS 18мм 6800 / лист",
            ],
            status="confirmed_with_thickness_note",
            note=(
                "PRO100-фасад 19 мм; подтверждённый проектом материал "
                "поставщика — EVOGLOSS 18 мм (толщина 18). Разница 1 мм "
                "зафиксирована отдельно, характеристика прайса не переписана."
            ),
            constructive_thickness_mm=18,
            source_unit="лист",
            spec_basis="alternative_thickness",
        ),
        _identity(
            "mat:ncs:hdf3", MATERIAL_NCS, "hdf", 3,
            "ХДФ 3 мм, задняя стенка", 305, catalog,
            [
                "PRO100: ДВП/Задняя стенка ДВП, толщина 3 мм",
                "смета 29.06: ЛХДФ/ХДФ (лист)",
                "действующий прайс: CAT-00305 ХДФ 1380 / лист",
            ],
            source_unit="лист",
        ),
        _identity(
            "mat:kronospan:ldsp16", MATERIAL_KRONOSPAN, "ldsp", 16,
            "ЛДСП 16 мм, декор 5500 SU Wiąz Szlachetny", None, catalog,
            [
                "PRO100: ЛДСП\\Kronospan\\...\\5500 SU Wiąz Szlachetny",
                "в текущем прайсе нет подтверждённой позиции Kronospan 5500",
            ],
            status="missing_price",
            note=(
                "Нет доказанного артикула/цены в действующем прайсе; "
                "подмена бренда или декора запрещена."
            ),
            source_unit="лист",
        ),
        _identity(
            "mat:kronospan:facade19", MATERIAL_KRONOSPAN, "facades", 19,
            "МДФ 18 мм, EVOGLOSS P101 Bianco (плёнка)", 306, catalog,
            [
                "PRO100: детали «МДФ» толщиной 19 мм",
                "КП 29.06: фасады Evogloss P101 Bianco",
                "действующий прайс: CAT-00306 EVOGLOSS 18мм 6800 / лист",
            ],
            status="confirmed_with_thickness_note",
            note=(
                "В PRO100 имя материала Kronospan, но имя детали — МДФ 19 мм; "
                "по КП фасад — EVOGLOSS 18 мм."
            ),
            constructive_thickness_mm=18,
            source_unit="лист",
            spec_basis="alternative_thickness",
        ),
        _identity(
            "mat:kronospan:hdf3", MATERIAL_KRONOSPAN, "hdf", 3,
            "ХДФ 3 мм, задняя стенка", 305, catalog,
            [
                "PRO100: Задняя стенка ДВП, толщина 3 мм",
                "действующий прайс: CAT-00305 ХДФ 1380 / лист",
            ],
            source_unit="лист",
        ),
        _identity(
            "edge:body:04x19", "Кромка ПВХ 0,4×19 (корпус)", "edge", 0.4,
            "EXTRAVERT 0,4*19", 12, catalog,
            [
                "смета 29.06, строка 16: EXTRAVERT 0,4*19, 18 / м, 100 м",
                "действующий прайс: CAT-00012 EXTRAVERT 0,4*19 18 / м",
            ],
            source_unit="м",
            spec_basis="alternative_edge_rule",
        ),
        _identity(
            "edge:body:08x19", "Кромка ПВХ 0,8×19 (корпус)", "edge", 0.8,
            "EXTRAVERT 0,8*19", 13, catalog,
            [
                "смета 29.06, строка 17: EXTRAVERT 0,8*19, 32 / м, 100 м",
                "действующий прайс: CAT-00013 EXTRAVERT 0,8*19 32 / м",
            ],
            source_unit="м",
            spec_basis="alternative_edge_rule",
        ),
        _identity(
            "edge:facade:1x22", "Кромка МДФ 1×22 (фасад)", "edge", 1.0,
            "EVO 1*22", 34, catalog,
            [
                "КП 29.06: фасады МДФ Evogloss",
                "смета 29.06, строка 44: EVO 1*22, 45 / м, 70 м",
                "действующий прайс: CAT-00034 EVO 1*22 45 / м",
            ],
            source_unit="м",
            spec_basis="alternative_edge_rule",
        ),
        _identity(
            "hw:profile:80g12",
            "80.G12.AL707 (профиль с 1-м закруглением)", "accessories", None,
            "GOLA профиль горизонтальный 3 м (C,L)", 478, catalog,
            [
                "PRO100 elements.txt: профиль 80.G12.AL707, 3 шт",
                "смета 29.06, строка 299: GOLA профиль горизонтальный 3 м, 3550",
                "действующий прайс: CAT-00478 GOLA 3550 / шт",
            ],
            source_unit="шт",
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:handle:right", "Дверная ручка правая", "handles", None,
            "Ручка торцевая", 493, catalog,
            [
                "PRO100 elements.txt: Дверная ручка правая, 2 шт",
                "действующий прайс: CAT-00493 Ручка торцевая 550 / шт",
            ],
            source_unit="шт",
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:leg:kitchen", "ножка кухонная", "accessories", None,
            "Регулируемая опора", 524, catalog,
            [
                "PRO100 elements.txt: ножка кухонная, 24 шт",
                "смета 29.06 / аудит: опора 50 / шт",
                "действующий прайс: CAT-00524 Регулируемая опора 50 / шт",
            ],
            source_unit="шт",
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:wall_cam:80416",
            "Подвеска CAMAR на саморезах универсальная 804.16.01.VI.00 белый",
            "accessories", None,
            "Настенный подвес (регулируемый)", 525, catalog,
            [
                "PRO100 elements.txt: подвеска CAMAR, 12 шт",
                "смета 29.06 / аудит: подвес 120 / шт",
                "действующий прайс: CAT-00525 Настенный подвес 120 / шт",
            ],
            source_unit="шт",
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:hinge:overlay", "петля накладная", "hinges", None,
            "Петля Hettich накладная с доводчиком", 124, catalog,
            [
                "PRO100 elements.txt: петля накладная, 15 шт",
                (
                    "бухгалтерская смета «Кухня ЛКР», строка 160: "
                    "Петля Hettich накладная с доводчиком, 357 / шт"
                ),
                "действующий прайс: CAT-00124 357 / шт",
            ],
            note=(
                "КП 29.06 упоминает Firmax; в действующем прайсе Firmax "
                "отсутствует, функциональный аналог Hettich 110° принят "
                "по прошлой смете."
            ),
            source_unit="шт",
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:hinge:overlay35", "Петля накладная d=35", "hinges", None,
            "Петля Hettich накладная с доводчиком", 124, catalog,
            [
                "PRO100 elements.txt: Петля накладная d=35, 12 шт",
                "действующий прайс: CAT-00124 357 / шт",
            ],
            note="d=35 — стандартная чашка; бренд в PRO100 не указан.",
            source_unit="шт",
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:aventos:kit",
            "AVENTOS HK-XS: комплект (силовой механизм + крепление фасада + крепление корпуса)",
            "accessories", None,
            "Поворотный подъемник HK-XS (2 рычага) с доводчиком", 366, catalog,
            [
                "PRO100 elements.txt: 3 компонента AVENTOS HK-XS, по 1 шт",
                (
                    "действующий прайс: CAT-00366 HK-XS (2 рычага) с "
                    "доводчиком 3869 / шт"
                ),
            ],
            note=(
                "Три компонента — один комплект; цена начисляется один раз, "
                "без двойного учёта."
            ),
            source_unit="шт",
            component_names=[
                "Подъемный механизм AVENTOS HK-XS: силовой механизм",
                "Подъемный механизм AVENTOS HK-XS: крепление фасада",
                "Подъемный механизм AVENTOS HK-XS: крепление корпуса",
            ],
            spec_basis="alternative_substitution",
        ),
        _identity(
            "hw:clip:plinth",
            "Клипса на цоколь для Опоры мебельной пласмасовой", "accessories",
            None, "Клипса на цоколь", None, catalog,
            [
                "PRO100 elements.txt: 12 шт",
                "в действующем прайсе подтверждённой позиции нет",
            ],
            status="missing_price", source_unit="шт",
        ),
        _identity(
            "hw:socket:triple", "Розетка 2 (тройная)", "accessories", None,
            "Розетка электрическая тройная", None, catalog,
            [
                "PRO100 elements.txt: 3 шт",
                "в действующем прайсе подтверждённой позиции нет",
            ],
            status="missing_price", source_unit="шт",
        ),
        _identity(
            "hw:screw:35x15", "Сaмoрeз 3.5 х 15 мм", "accessories", None,
            "Саморез 3,5×15", None, catalog,
            [
                "PRO100 elements.txt: 24 шт",
                "в действующем прайсе подтверждённой позиции нет",
            ],
            status="missing_price", source_unit="шт",
        ),
        _identity(
            "hw:screw:4x16", "Саморез 4х16", "accessories", None,
            "Саморез 4×16", None, catalog,
            [
                "PRO100 elements.txt: 64 шт",
                "в действующем прайсе подтверждённой позиции нет",
            ],
            status="missing_price", source_unit="шт",
        ),
    ]
    matches = []
    for identity in identities:
        if not identity["price_item_id"] or identity["status"] not in (
            "confirmed", "confirmed_with_thickness_note",
        ):
            continue
        matches.append({
            "source_name": identity["design_material"],
            "source_category": identity["role"],
            "source_unit": identity["source_unit"],
            "price_item_id": identity["price_item_id"],
            "grade": "confirmed",
            "confirmed_by": "project_evidence:REAL-KITCHEN-02",
            "note": "; ".join(identity["evidence"]),
            "spec_basis": identity.get("spec_basis", "original"),
        })
    return {
        "schema_version": "real-kitchen-02-material-identities-1.0",
        "project": "REAL-KITCHEN-02",
        "identities": identities,
        "matches": matches,
        "summary": {
            "identities": len(identities),
            "confirmed": sum(
                1 for item in identities if item["status"] in (
                    "confirmed", "confirmed_with_thickness_note"
                )
            ),
            "missing_price": sum(
                1 for item in identities if item["status"] == "missing_price"
            ),
            "matches": len(matches),
        },
    }


__all__ = [
    "CHARACTERISTIC_OVERLAY",
    "DB_PATH",
    "EXTRA_ITEM_IDS",
    "MATERIAL_KRONOSPAN",
    "MATERIAL_NCS",
    "build_material_identities",
    "load_project_catalog",
]
