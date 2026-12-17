"""Подбор цен из прайса для полного CostBreakdown (P0-02).

`selected_materials`/`selected_hardware` содержат только ЛДСП, фасады, кромку,
петли и ящики. ХДФ, GOLA, LED, столешница и крепёж раньше не тарифицировались
вообще. Здесь они подбираются из активных позиций прайса по категории/названию
с проверкой единицы измерения. Если подходящей цены нет — ключ отсутствует,
и `build_cost_lines` помечает строку как «цена не задана».
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.estimate import PriceCatalog
from app.models.price import PriceItem
from app.services.price_source import resolve_db_path

# key → (наборы синонимов, ожидаемая единица или None)
PRICE_BOOK_RULES: dict[str, tuple[tuple[tuple[str, ...], ...], str | None]] = {
    "hdf": ((("хдф", "лхдф"),), "лист"),
    "gola_horizontal": ((("gola", "гола"), ("горизонт",)), "шт"),
    "gola_vertical": ((("gola", "гола"), ("вертик",)), "шт"),
    "led_strip": ((("led", "подсвет"), ("бухт", "лент", "полос")), "м"),
    "led_profile": ((("профиль",), ("подсвет",)), "шт"),
    "led_power": ((("блок питания", "драйвер"),), "шт"),
    "led_sensor": ((("датчик", "сенсор"),), "шт"),
    "countertop": ((("столешниц",),), "м"),
    "confirmat": ((("конфирмат",),), "шт"),
    "adjustable_feet": ((("опора",), ("регулир",)), "шт"),
    "wall_mount": ((("подвес",),), "шт"),
    "plinth": ((("цокол",),), "шт"),
    "handles": ((("ручк",),), "шт"),
    # P1-09: позиции с количеством, у которых раньше не было строки в чате/КП.
    "rods_round": ((("штанга",), ("кругл",)), "шт"),
    "rods_rectangular": ((("штанга",), ("прямоуг", "антискольз")), "шт"),
    "bottle_holder": ((("бутылочниц", "корзин"),), "шт"),
    "cutlery_tray": ((("лоток",), ("прибор",)), "шт"),
    "drying_rack": ((("сушк",),), "шт"),
    "hygienic_mat": ((("гигиен", "коврик"),), "шт"),
    "ventilation_grille": ((("решётк", "решетк"), ("вентиляц",)), "шт"),
    "drawers_internal": ((("ящик",), ("внутренн",)), "шт"),
    # Этап 12: комплектующие витрин, металлокаркасы и цоколь.
    "aluminum_frame_profile": ((("алюмин",), ("профиль", "рамк")), "шт"),
    "metal_frame": ((("металл", "метал"), ("каркас",)), "шт"),
    "plinth_corner": ((("уголок", "уголк"), ("цокол", "плинтус")), "шт"),
    # P1-07: механизмы открывания вместо ручек.
    "push_hinge": ((("push", "пуш"), ("петл", "механизм")), "шт"),
    "lift_mechanism": ((("подъемник", "подъёмник", "лифт", "lift"),), "шт"),
}

# Подтверждённые справочные цены для позиций, которых может не быть в
# конкретном прайсе. Это не «средняя цена» и не подгонка: уголок цоколя —
# 250 ₽/компл. из fastener_calc, профиль витрины — 1 400 ₽/шт из архива.
PRICE_FALLBACKS: dict[str, float] = {
    "plinth_corner": 250.0,
    "aluminum_frame_profile": 1400.0,
}


def apply_price_fallbacks(price_book: dict[str, float] | None) -> dict[str, float]:
    """Дополнить снимок цен подтверждёнными справочными позициями."""
    result = dict(price_book or {})
    for key, value in PRICE_FALLBACKS.items():
        result.setdefault(key, value)
    return result


def _text(item: PriceItem) -> str:
    return f"{item.name or ''} {item.category or ''}".casefold()


def _matches(item: PriceItem, groups: tuple[tuple[str, ...], ...]) -> bool:
    text = _text(item)
    return all(any(term in text for term in group) for group in groups)


async def load_price_book(session: AsyncSession) -> dict[str, float]:
    """Собрать цены для строк, которых нет в выбранных материалах.

    Возвращает {ключ: цена}. Единица измерения проверяется: цена столешницы за
    м² не должна попасть в строку «за метр».
    """
    result = await session.execute(
        select(PriceItem)
        .where(
            PriceItem.is_active == 1,
            PriceItem.unit_price.is_not(None),
            PriceItem.unit_price > 0,
            PriceItem.requires_manual_price == 0,
        )
        .order_by(PriceItem.id)
    )
    items = result.scalars().all()

    book: dict[str, float] = {}
    for key, (groups, expected_unit) in PRICE_BOOK_RULES.items():
        for item in items:
            if not _matches(item, groups):
                continue
            unit = (item.price_unit or "").strip().lower()
            if expected_unit and unit and unit != expected_unit:
                continue
            book[key] = float(item.unit_price)
            break

    # Кромка — по толщине (P0-07), а не подстрокой названия.
    for item in items:
        if "кромк" not in _text(item):
            continue
        thickness = getattr(item, "thickness_mm", None)
        try:
            thickness_value = float(thickness) if thickness is not None else None
        except (TypeError, ValueError):
            thickness_value = None
        if thickness_value == 1.0:
            book.setdefault("edge_mdf_1mm", float(item.unit_price))
        elif thickness_value in (0.4, 0.8, 2.0):
            book.setdefault(f"edge_{thickness_value:g}", float(item.unit_price))

    return book


def load_price_book_sync(db_path: str | Path | None = None) -> dict[str, float]:
    """Синхронный подбор цен из SQLite — для веба и КП без async-сессии.

    Тот же набор правил `PRICE_BOOK_RULES`, что и в `load_price_book`:
    ХДФ, крепёж, цоколь, LED, подъёмники, ручки, столешница.
    """
    import sqlite3
    from types import SimpleNamespace

    path = resolve_db_path(db_path)
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select name, category, unit_price, price_unit, thickness_mm "
            "from price_items where is_active=1 and unit_price is not null "
            "and unit_price > 0 and coalesce(requires_manual_price, 0) = 0 "
            "order by id"
        ).fetchall()
    finally:
        connection.close()

    items = [
        SimpleNamespace(
            name=row["name"],
            category=row["category"],
            unit_price=row["unit_price"],
            price_unit=row["price_unit"],
            thickness_mm=row["thickness_mm"],
        )
        for row in rows
    ]
    return build_price_book(items)


def build_price_book(items: Iterable[Any]) -> dict[str, float]:
    """Синхронный вариант для тестов: items — объекты с name/category/price."""
    class _Item:
        def __init__(self, raw: Any):
            self.name = getattr(raw, "name", "")
            self.category = getattr(raw, "category", "")
            self.unit_price = getattr(raw, "unit_price", None)
            self.price_unit = getattr(raw, "price_unit", "")
            self.thickness_mm = getattr(raw, "thickness_mm", None)

    dummy = [_Item(i) for i in items]
    book: dict[str, float] = {}
    for key, (groups, expected_unit) in PRICE_BOOK_RULES.items():
        for item in dummy:
            if item.unit_price is None or float(item.unit_price) <= 0:
                continue
            if not _matches(item, groups):
                continue
            unit = (item.price_unit or "").strip().lower()
            if expected_unit and unit and unit != expected_unit:
                continue
            book[key] = float(item.unit_price)
            break

    for item in dummy:
        if "кромк" not in _text(item):
            continue
        thickness = getattr(item, "thickness_mm", None)
        try:
            thickness_value = float(thickness) if thickness is not None else None
        except (TypeError, ValueError):
            thickness_value = None
        if thickness_value == 1.0:
            book.setdefault("edge_mdf_1mm", float(item.unit_price))
        elif thickness_value in (0.4, 0.8, 2.0):
            book.setdefault(f"edge_{thickness_value:g}", float(item.unit_price))
    return book

def load_price_catalog_sync(db_path: str | Path | None = None) -> PriceCatalog:
    """Снимок прайса с SKU/ID для канонической сметы.

    В отличие от `load_price_book_sync` (только цены по ключам), здесь
    сохраняются артикулы и единицы: смета должна ссылаться на конкретную
    позицию прайса, а не на «примерно похожее название».
    """
    import sqlite3
    from types import SimpleNamespace

    path = resolve_db_path(db_path)
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select id, sku, name, category, unit_price, price_unit "
            "from price_items where is_active=1 and unit_price is not null "
            "and unit_price > 0 order by id"
        ).fetchall()
    finally:
        connection.close()

    items = [
        SimpleNamespace(
            id=row["id"],
            sku=row["sku"],
            name=row["name"],
            category=row["category"],
            unit_price=row["unit_price"],
            price_unit=row["price_unit"],
        )
        for row in rows
    ]
    return PriceCatalog.from_items(items)
