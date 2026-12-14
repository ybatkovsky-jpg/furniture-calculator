"""Три комплектации для деталировки БАЗИС: смета, раскрой, неизвестные цены.

Проверяется, что новый слой не считает цену заново: он переносит количества
из `build_procurement` в комплектацию, а работы/прибыль/монтаж считает
существующий `calculate_cost`. Неизвестная кромка 43 мм не превращается в
ноль и остаётся в missing.
"""

from __future__ import annotations

from app.services.bazis_spec import BazisSpec
from app.services.bazis_tier_estimate import panel_role, tier_estimate


def item(item_id: int, name: str, price: float, unit: str, *, category: str,
         thickness: float | None = None, sku: str | None = None, **extra) -> dict:
    return {
        "id": item_id,
        "name": name,
        "category": category,
        "unit_price": price,
        "price_unit": unit,
        "thickness_mm": thickness,
        "brand": extra.get("brand"),
        "sku": sku,
        "sheet_width_mm": extra.get("sheet_width_mm"),
        "sheet_height_mm": extra.get("sheet_height_mm"),
        "grain_direction": extra.get("grain_direction"),
    }


def catalog() -> dict[str, list[dict]]:
    return {
        "ldsp": [
            item(1, "ТОМЛЕСДРЕВ белый", 3600, "лист", category="ЛДСП", thickness=16,
                 sku="TOM-16", sheet_width_mm=2800, sheet_height_mm=2070,
                 grain_direction="нет"),
            item(2, "LAMARTY однотон", 5100, "лист", category="ЛДСП", thickness=16,
                 sku="LAM-16", sheet_width_mm=2800, sheet_height_mm=2070,
                 grain_direction="нет"),
            item(3, "EGGER ЛДСП", 6650, "лист", category="ЛДСП", thickness=16,
                 sku="EGG-16", sheet_width_mm=2750, sheet_height_mm=1830,
                 grain_direction="нет"),
        ],
        "facades": [
            item(10, "ФАСАДЫ ПВХ ЭФТРИ ПРОСТАЯ ФРЕЗЕРОВКА (I ГРУППА) 18 мм", 4751, "м²",
                 category="ЭФТРИ ПВХ", thickness=18, sku="PVC-18"),
            item(11, "ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ", 6300, "м²", category="Фасады",
                 thickness=18, sku="ACR-18"),
            item(12, "ФАСАДЫ АКРИЛОВЫЕ 18ММ ГЛЯНЕЦ МЕТАЛЛИК", 6900, "м²", category="Фасады",
                 thickness=18, sku="ACR-18-M"),
        ],
        "edge": [
            item(20, "EXTRAVERT 0,4*19", 18, "м", category="Кромка", thickness=0.4),
            item(21, "EGGER 0,4*19", 17.5, "м", category="Кромка", thickness=0.4),
            item(22, "AGT SUPRAMAT 1*22", 113, "м", category="Кромка", thickness=1.0),
        ],
        "hinges": [
            item(30, "Петля EVO накладная 90°", 200, "шт", category="Петли"),
            item(31, "Петля Боярд EVO 155°", 310, "шт", category="Петли"),
            item(32, "Петля Blum накладная 110°", 550, "шт", category="Петли"),
        ],
        "drawers": [
            item(40, "Ящик СТАРТ h=86", 1656, "шт", category="Ящики"),
            item(41, "Ящик Avantech You 101", 4875, "шт", category="Ящики"),
            item(42, "Ящик LEGRABOX 144", 10445, "шт", category="Ящики"),
        ],
        "handles": [item(50, "Ручка торцевая", 550, "шт", category="Ручки")],
    }


def spec() -> BazisSpec:
    return BazisSpec(
        project={"name": "test", "number": None},
        products=[
            {
                "panels": [
                    {
                        "name": "Дно",
                        "material": "ЛДСП 16мм\rLDSP/16",
                        "length_mm": 1000,
                        "width_mm": 500,
                        "thickness_mm": 16,
                        "quantity": 1,
                        "edges": [
                            {"name": "Кромка K04x19-S1", "length_mm": 704, "width_mm": 19,
                             "thickness_mm": 0.4, "side": 1},
                            {"name": "Кромка K04x43-S/ST", "length_mm": 600, "width_mm": 43,
                             "thickness_mm": 0.4, "side": 2},
                        ],
                    },
                    {
                        "name": "Фасад",
                        "material": "Фасад 16мм\rF/16",
                        "length_mm": 400,
                        "width_mm": 700,
                        "thickness_mm": 16,
                        "quantity": 1,
                        "edges": [],
                    },
                ],
                "extra_materials": [
                    {"name": "Демпфер силиконовый", "quantity": None, "unit": None,
                     "purchase_verified": False},
                    {"name": "Уголок", "quantity": None, "unit": None,
                     "purchase_verified": False},
                    {"name": "Петля накладная", "quantity": None, "unit": None,
                     "purchase_verified": False},
                ],
                "object_inventory": [],
            }
        ],
    )


def test_panel_role_by_material() -> None:
    assert panel_role("ЛДСП 16мм\rLDSP/16") == "ldsp"
    assert panel_role("Фасад 16мм\rF/16") == "facades"
    assert panel_role("Столешница 38мм\rST/38") == "countertop"
    assert panel_role("Кромка K04x19") is None


def test_three_tiers_price_the_same_detail() -> None:
    results = [tier_estimate(spec(), tier_key=key, catalog=catalog(),
                             hardware_counts={"hinges": 2, "handles": 1})
               for key in ("base", "standard", "comfort")]
    prices = [float(row["procurement"]["known_purchase_cost_rub"]) for row in results]
    assert all(price and price > 0 for price in prices)
    assert prices[0] < prices[1] < prices[2]
    for row in results:
        assert row["lines_match_subtotal"]
        assert row["financial"]["purchase_known"] == float(
            row["procurement"]["known_purchase_cost_rub"]
        )
        assert row["financial"]["final_cash"] == round(
            row["financial"]["furniture_cash"] + row["financial"]["delivery_client"], 2
        )
        assert row["financial"]["manufacturing"] > 0
        assert row["financial"]["profit"] > 0
        assert row["financial"]["installation"] > 0
        assert row["estimate"].can_approve is False
        assert row["complete"] is False


def test_unknown_prices_are_missing_not_zero() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    missing_names = " ".join(str(m.get("source") or "") for m in row["missing"])
    assert "K04x43" in missing_names
    assert "Демпфер" in missing_names
    assert "Уголок" in missing_names
    # Демпфер/уголок не попали в строки с нулевой ценой.
    line_names = " ".join(str(line.get("price_name") or "") for line in row["procurement"]["lines"])
    assert "Демпфер" not in line_names
    assert "Уголок" not in line_names


def test_sheet_nesting_is_shared_for_same_material() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    lines = [line for line in row["procurement"]["lines"] if line.get("quantity_basis") == "geometric_sheet_nesting"]
    assert lines, "ожидался раскрой листа"
    assert lines[0]["quantity_basis"] == "geometric_sheet_nesting"
    assert lines[0]["unit"] == "лист"
    assert float(lines[0]["quantity"]) >= 1


def test_components_sum_to_purchase() -> None:
    row = tier_estimate(spec(), tier_key="standard", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    total = sum(row["components"].values())
    assert abs(total - float(row["procurement"]["known_purchase_cost_rub"])) <= 0.05

def test_35_percent_override_is_not_approved_policy() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1},
                        profit_rate=0.35)
    assert row["policy"]["profit_rate"] == 0.35
    assert row["policy"]["status"] == "scenario"
    assert row["policy"]["compliance_issues"]
    assert row["diagnostic_only"] is True
    assert row["estimate"].can_approve is False


def test_real_price_items_replace_synthetic_ids_and_keep_articles() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    lines = row["procurement"]["lines"]
    assert lines
    # Никаких 900000/950000: только реальные позиции каталога.
    assert all(int(line["price_item_id"]) < 900000 for line in lines)
    assert all(line.get("sku") or line.get("internal_id") for line in lines)
    assert {line["price_item_id"] for line in lines} >= {1, 20, 30, 50}
    # Артикулы сохранены, а не заменены именем комплектации.
    articles = {row["assignments"][i]["article"] for i in range(len(row["assignments"]))}
    assert "TOM-16" in articles


def test_facade_thickness_is_not_substituted() -> None:
    # В прайсе только фасады 18 мм, а CAD-фасад 16 мм: цена не подставляется.
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    facade_lines = [
        line for line in row["procurement"]["lines"]
        if "фасад" in str(line.get("price_category") or "").casefold()
    ]
    assert facade_lines == []
    assert any(
        item.get("category") == "material_incompatible"
        and "Фасад" in str(item.get("source"))
        for item in row["missing"]
    )
    assert any("толщина не подменялась" in note for note in row["geometry_notes"])


def test_joint_nesting_and_delivery_are_order_level() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    assert row["joint_nesting_scope"] == "order"
    assert row["financial"]["delivery_trips"] == 1
    assert row["financial"]["delivery_charged_once"] == 10_000
    assert row["financial"]["final_cash"] == round(
        row["financial"]["furniture_cash"] + 10_000, 2
    )


def test_unverified_hardware_quantity_is_priced_but_not_confirmed() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    names = {item["source"] for item in row["unverified_quantities"]}
    assert "Петля EVO накладная 90°" in names
    assert "Ручка торцевая" in names
    assert all(item["category"] == "quantity_unverified"
               for item in row["unverified_quantities"])
    assert row["complete"] is False


def test_missing_sheet_thickness_blocks_16mm_carcass_pricing() -> None:
    catalog_without_thickness = catalog()
    for item in catalog_without_thickness["ldsp"]:
        item["thickness_mm"] = None
    row = tier_estimate(spec(), tier_key="base",
                        catalog=catalog_without_thickness,
                        hardware_counts={"hinges": 2, "handles": 1})
    ldsp_lines = [
        line for line in row["procurement"]["lines"]
        if line.get("role") == "ldsp"
    ]
    # 16 и 32 мм нельзя смешивать: позиция без подтверждённой толщины не
    # получает цену «по умолчанию 16 мм».
    assert ldsp_lines == []
    assert any(
        item.get("category") == "material_incompatible"
        and "ЛДСП" in str(item.get("source") or "")
        for item in row["missing"]
    )
    assert row["assumptions"] == []


def test_missing_grain_direction_is_not_forced() -> None:
    catalog_without_grain = catalog()
    for item in catalog_without_grain["ldsp"]:
        item["grain_direction"] = None
    row = tier_estimate(spec(), tier_key="base",
                        catalog=catalog_without_grain,
                        hardware_counts={"hinges": 2, "handles": 1})
    assert [line for line in row["procurement"]["lines"]
            if line.get("role") == "ldsp"] == []
    assert any(
        item.get("reason") == "grain_convention_unverified"
        for item in row["missing"]
    )


def test_32mm_sheet_price_never_prices_16mm_carcass() -> None:
    catalog_32 = catalog()
    for item in catalog_32["ldsp"]:
        item["thickness_mm"] = 32
        item["name"] = f"{item['name']} 32 мм"
    row = tier_estimate(spec(), tier_key="base", catalog=catalog_32,
                        hardware_counts={"hinges": 2, "handles": 1})
    assert [line for line in row["procurement"]["lines"]
            if line.get("role") == "ldsp"] == []
    assert all("32" not in str(line.get("price_name") or "")
               for line in row["procurement"]["lines"])
    assert any(item.get("category") == "material_incompatible"
               for item in row["missing"])


def test_unconfirmed_characteristic_never_becomes_known_purchase() -> None:
    catalog_without_thickness = catalog()
    for item in catalog_without_thickness["ldsp"]:
        item["thickness_mm"] = None
    row = tier_estimate(spec(), tier_key="base",
                        catalog=catalog_without_thickness,
                        hardware_counts={"hinges": 2, "handles": 1})
    financial = row["financial"]
    assert abs(
        financial["purchase_known"]
        - financial["purchase_confirmed"]
        - financial["purchase_assumed"]
        - financial["purchase_unverified_quantity"]
    ) <= 0.01
    assert financial["purchase_assumed"] == 0
    assert financial["purchase_unverified_quantity"] > 0
    assert row["client_price"]["available"] is False
    assert row["client_price"]["status"] == "blocked"
    assert row["client_price"]["amount_cash"] is None
    assert row["client_price"]["blocking_reasons"]
    assert row["estimate"].can_approve is False


def test_incomplete_procurement_never_has_client_amount() -> None:
    row = tier_estimate(spec(), tier_key="base", catalog=catalog(),
                        hardware_counts={"hinges": 2, "handles": 1})
    assert row["client_price"]["amount_cash"] is None
    assert row["client_price"]["amount_noncash"] is None
    assert row["client_price"]["diagnostic_amount_cash"] > 0
    assert row["complete"] is False
