"""Варианты КП: атрибуты, артикулы и геометрия фасада (пакет 2026-12-14).

Проверяем то, чего раньше не было:
* выбор не зависит от порядка цен — несовместимая по толщине/назначению
  позиция отбрасывается, даже если она дешевле или стоит первой;
* в снимок варианта попадают артикулы и статус проверки;
* смена толщины фасада меняет фиксируемую геометрию изделия;
* снимок переживает сериализацию/десериализацию.
"""

from __future__ import annotations

from app.domain.facade_geometry import apply_facade_thickness, facade_geometry
from app.services.kp_variants import Variant, build_variants

MODULES = [
    {
        "type": "lower_base",
        "width": 800,
        "depth": 560,
        "height": 820,
        "quantity": 1,
        "facades": {"count": 2},
        "drawers": {"count": 0},
    }
]


def _item(
    item_id: int,
    name: str,
    price: float,
    unit: str,
    *,
    category: str = "",
    thickness: float | None = 16,
    sku: str | None = None,
    brand: str | None = None,
    sheet: tuple[int, int] | None = None,
    status: str = "legacy",
) -> dict:
    return {
        "id": item_id,
        "name": name,
        "category": category,
        "unit_price": price,
        "price_unit": unit,
        "thickness_mm": thickness,
        "sku": sku,
        "brand": brand,
        "sheet_width_mm": sheet[0] if sheet else None,
        "sheet_height_mm": sheet[1] if sheet else None,
        "confirmation_status": status,
    }


def base_catalog(**overrides) -> dict[str, list[dict]]:
    """Каталог, где правила ступеней заведомо выполняются."""
    catalog = {
        "ldsp": [
            # Специально «неправильная» позиция идёт первой и дешевле.
            _item(1, "ТОМЛЕСДРЕВ 18 мм", 1000, "лист", category="ЛДСП", thickness=18),
            _item(
                2,
                "ТОМЛЕСДРЕВ белый 16 мм",
                9000,
                "лист",
                category="ЛДСП",
                thickness=16,
                sku="TOM-16-W",
                brand="ТОМЛЕСДРЕВ",
                sheet=(2800, 2070),
            ),
            _item(
                3,
                "LAMARTY однотон 16 мм",
                5100,
                "лист",
                category="ЛДСП",
                thickness=16,
                sku="LAM-16",
                brand="LAMARTY",
                sheet=(2800, 2070),
            ),
            _item(
                4,
                "EGGER ЛДСП 16 мм",
                6650,
                "лист",
                category="ЛДСП",
                thickness=16,
                sku="EGG-16",
                brand="EGGER",
                sheet=(2750, 1830),
            ),
        ],
        "facades": [
            _item(
                10,
                "ФАСАДЫ ПВХ ЭФТРИ ПРОСТАЯ ФРЕЗЕРОВКА (I ГРУППА) 18 мм",
                5000,
                "м²",
                category="ЭФТРИ ПВХ",
                thickness=18,
                sku="PVC-18-MAT",
            ),
            _item(
                11,
                "ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ",
                6300,
                "м²",
                category="Фасады",
                thickness=18,
                sku="ACR-18-MAT",
            ),
            _item(
                12,
                "ФАСАДЫ АКРИЛОВЫЕ 18ММ ГЛЯНЕЦ МЕТАЛЛИК",
                6900,
                "м²",
                category="Фасады",
                thickness=18,
                sku="ACR-18-MET",
            ),
            # Не фасад по единице: цена листа не должна попасть в м².
            _item(13, "Стеновая панель 18 мм", 900, "лист", category="ЛДСП", thickness=18),
        ],
        "edge": [
            _item(20, "EXTRAVERT 0,4*19", 18, "м", category="Кромка", thickness=0.4),
            _item(21, "EGGER 0,4*19", 17.5, "м", category="Кромка", thickness=0.4),
            _item(22, "AGT SUPRAMAT 1*22", 113, "м", category="Кромка", thickness=1.0),
            # Узкая кромка 12 мм не подходит для плиты 16 мм.
            _item(23, "EXTRAVERT 0,4*12", 5, "м", category="Кромка", thickness=0.4),
        ],
        "hinges": [
            _item(30, "Петля EVO накладная 90°", 200, "шт", category="Петли"),
            _item(31, "Петля Боярд EVO 155°", 310, "шт", category="Петли"),
            _item(32, "Петля Blum накладная 110°", 550, "шт", category="Петли"),
        ],
        "drawers": [
            _item(40, "Ящик СТАРТ h=86", 1656, "шт", category="Ящики"),
            _item(41, "Ящик Avantech You 101", 4875, "шт", category="Ящики"),
            _item(42, "Ящик LEGRABOX 144", 10445, "шт", category="Ящики"),
        ],
        "handles": [_item(50, "Ручка торцевая", 550, "шт", category="Ручки")],
    }
    catalog.update(overrides)
    return catalog


def test_incompatible_thickness_is_not_chosen_by_price() -> None:
    """Дешёвая 18-мм ЛДСП не должна попасть в корпус 16 мм."""
    variants = build_variants(MODULES, catalog=base_catalog())
    base = variants[0]
    assert base.articles
    ldsp = next(item for item in base.articles if item["role"] == "ldsp")
    assert ldsp["name"] == "ТОМЛЕСДРЕВ белый 16 мм"
    assert ldsp["thickness_mm"] == 16
    assert ldsp["sku"] == "TOM-16-W"
    assert base.selection["ldsp"]["compatibility"] == "verified"


def test_wrong_unit_is_rejected_for_facade() -> None:
    """Позиция «за лист» не может стать фасадом «за м²»."""
    variants = build_variants(MODULES, catalog=base_catalog())
    for variant in variants:
        facade = next(item for item in variant.articles if item["role"] == "facades")
        assert facade["unit"] == "м²"
        assert facade["name"] != "Стеновая панель 18 мм"


def test_articles_and_selection_survive_roundtrip() -> None:
    variant = build_variants(MODULES, catalog=base_catalog())[0]
    restored = Variant.from_dict(variant.as_dict())
    assert restored.articles == variant.articles
    assert restored.selection == variant.selection
    assert restored.geometry == variant.geometry
    assert restored.facade_thickness_mm == variant.facade_thickness_mm


def test_facade_thickness_changes_geometry() -> None:
    """18-мм фасад: глубина изделия +2 мм, створка считается с зазорами."""
    variant = build_variants(MODULES, catalog=base_catalog())[0]
    assert variant.facade_thickness_mm == 18
    geometry = variant.geometry[0]
    assert geometry["depth_delta_mm"] == 2
    assert geometry["overall_depth_mm"] == 562
    assert geometry["leaf_width_mm"] == 395.5
    assert geometry["leaf_height_mm"] == 816


def test_facade_geometry_rejects_impossible_door() -> None:
    module = {"width": 5, "height": 700, "depth": 500, "facades": {"count": 2}}
    try:
        facade_geometry(module, 18)
    except ValueError as error:
        assert "ширина створки" in str(error)
    else:  # pragma: no cover - защита от молчаливого нуля
        raise AssertionError("ожидалась ошибка геометрии")


def test_apply_facade_thickness_does_not_mutate_modules() -> None:
    modules = [dict(MODULES[0])]
    adjusted, report = apply_facade_thickness(modules, 19)
    assert "facade_thickness_mm" not in modules[0]
    assert adjusted[0]["facade_thickness_mm"] == 19
    assert report[0]["depth_delta_mm"] == 3


def test_unknown_attributes_are_reported_not_silent() -> None:
    """Толщина/формат неизвестны → статус assumed и предупреждение."""
    catalog = base_catalog()
    catalog["ldsp"] = [
        _item(
            2,
            "ТОМЛЕСДРЕВ белый",
            9000,
            "лист",
            category="ЛДСП",
            thickness=None,
            brand=None,
            sheet=None,
        )
    ]
    variant = build_variants(MODULES, catalog=catalog)[0]
    assert variant.selection["ldsp"]["compatibility"] == "assumed"
    assert any("толщина листа не задана" in warning for warning in variant.warnings)
    assert any("формат листа не задан" in warning for warning in variant.warnings)


def test_narrow_edge_is_rejected() -> None:
    catalog = base_catalog()
    catalog["edge"] = [_item(23, "EXTRAVERT 0,4*12", 5, "м", category="Кромка", thickness=0.4)]
    variant = build_variants(MODULES, catalog=catalog)[0]
    assert variant.selection["edge"]["compatibility"] == "mismatch"
    assert not variant.can_issue_kp
