"""Этап 10: коммерческая валидация и параметрический ввод."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.web.server import app, DB_PATH
from scripts.stage10_commercial_validation import (
    compare,
    estimate_archive,
    estimate_current,
    load_orders,
)
from app.services.sales_manual_order import (
    SALES_MANUAL_HTML,
    estimate_manual_order,
    parse_order_text,
    render_client_kp,
    render_internal_estimate,
)

HAS_PRICE_DB = Path(DB_PATH).is_file()


def test_fixture_has_five_anonymized_orders_and_no_historical_input():
    orders = load_orders()
    assert len(orders) == 5
    assert len({order["id"] for order in orders}) == 5
    assert {order["id"] for order in orders} == {
        "ARCH-01", "ARCH-02", "ARCH-03", "ARCH-04", "ARCH-05",
    }
    for order in orders:
        assert "historical" in order
        assert "modules" in order or order.get("reference_configuration")
        # Исторические строки лежат отдельно от входа расчёта.
        assert order.get("modules") != order["historical"]["lines"]
        assert "book" not in order and "client" not in order and "folder" not in order
        for module in order.get("modules") or []:
            assert "price" not in module and "amount" not in module


def test_five_archived_orders_have_full_specs_and_three_current_variants():
    orders = load_orders()
    errors = []
    for order in orders:
        archive = estimate_archive(order)
        comparison = compare(order, archive)
        current = estimate_current(order)
        assert archive["missing_prices"] == []
        assert archive["lines"]
        assert abs(archive["line_total"] - archive["cost_price"]) <= 0.02
        assert comparison["cost_error"] is not None
        errors.append(comparison["cost_error"])
        assert set(current["variants"]) == {"standard", "premium", "vip"}
        for variant in current["variants"].values():
            assert variant["lines"]
            if HAS_PRICE_DB:
                assert variant["missing_prices"] == []
                assert variant["lines_match"] is True
        assert current["variants"]["standard"]["can_issue_kp"] is False
    # Этап 12 добавил в смету алюминиевые рамки витрин и уголки цоколя.
    # ARCH-04 перестал укладываться в 10 % — фиксируем это честно, а не
    # возвращаем старую цифру подгонкой или исключением компонента.
    assert sum(1 for error in errors if abs(error) <= 0.10) == 4
    # Честная фиксация: три заказа пока не укладываются в 5 % до
    # подтверждения спорных категорий; тест не даёт объявить это успехом.
    assert sum(1 for error in errors if abs(error) <= 0.05) == 2


def test_deviation_over_five_percent_is_explicitly_reported():
    order = load_orders()[2]
    comparison = compare(order, estimate_archive(order))
    flagged = {row["category"] for row in comparison["deviations"]}
    assert "edge_08" in flagged
    assert "ldsp" in flagged
    assert comparison["within_5"] is False


def test_text_scenarios_kitchen_wardrobe_storage_and_nonstandard():
    cases = {
        "kitchen": ("кухня 3000×2550, глубина 560; 5 нижних по 600 с 2 дверями; "
                    "5 верхних по 600; 2 пенала по 600 с 2 дверями; "
                    "пожелание: без ручек, подсветка", "kitchen", 12),
        "wardrobe": ("гардеробная 3000×600, высота 2550; 3 секции по 1000 "
                     "с 2 дверями; пожелание: раздвижные двери", "wardrobe", 3),
        "storage": ("шкаф 2000×550, высота 2550; 1 пенал по 2000 с 4 дверями; "
                    "пожелание: хранение одежды", "storage", 1),
        "nonstandard": ("стеллаж 1200×400, высота 2000; 5 полок; "
                        "пожелание: открытый", "storage", 1),
    }
    for name, (text, room_type, count) in cases.items():
        parsed = parse_order_text(text)
        assert parsed["room_type"] == room_type, name
        assert len(parsed["modules"]) == count, name
        result = estimate_manual_order({"text": text})
        assert set(result["variants"]) == {"standard", "premium", "vip"}
        standard = result["variants"]["standard"]
        assert standard["lines"]
        if HAS_PRICE_DB:
            assert standard["missing_prices"] == []
        assert standard["can_issue_kp"] is False


def test_manual_ui_has_copy_presets_filling_and_purchase_spec():
    for token in (
        "duplicateRow", "addPreset", "Предложенное рациональное наполнение",
        "Закупочная спецификация", "/api/sales/kp", "/api/sales/estimate",
        "tomlesdrev_ldsp", "Открыть клиентское КП", "Открыть внутреннюю смету",
        "Открытый модуль",
    ):
        assert token in SALES_MANUAL_HTML


def test_client_kp_has_three_variants_without_internal_data():
    payload = {
        "room_type": "storage",
        "material": "tomlesdrev_ldsp",
        "modules": [{
            "type": "penal", "width": 1000, "height": 2550, "depth": 450,
            "doors": 2, "drawers": 0, "shelves": 5, "opening": "hinged",
        }],
    }
    result = estimate_manual_order(payload)
    html = render_client_kp(result, payload)
    for label in ("Стандарт", "Премиум", "VIP"):
        assert label in html
    assert "Не является офертой" in html
    assert "Преимущества комплектации" in html
    assert "Состав мебели" in html
    assert "Стеклянные полки" not in html  # у этого заказа их нет
    for internal_marker in (
        "Себестоимость", "Закупочная спецификация", "Артикул",
        "Цена закупки", "Прибыль", "profit", "cost_price",
    ):
        assert internal_marker not in html

    internal = render_internal_estimate(result, payload)
    for marker in (
        "Себестоимость", "Закупочная спецификация", "Артикул",
        "Прибыль", "Не передавать клиенту",
    ):
        assert marker in internal


def test_kp_endpoint_returns_printable_html():
    client = TestClient(app)
    response = client.post("/api/sales/kp", json={
        "room_type": "storage",
        "material": "tomlesdrev_ldsp",
        "modules": [{
            "type": "penal", "width": 1000, "height": 2550, "depth": 450,
            "doors": 2, "drawers": 0, "shelves": 5, "opening": "hinged",
        }],
    })
    assert response.status_code == 200
    assert "Предварительное коммерческое предложение" in response.text
    assert "Стандарт" in response.text
    assert "Закупочная спецификация" not in response.text
    assert "Себестоимость" not in response.text


def test_internal_estimate_endpoint_is_separate_from_client_kp():
    client = TestClient(app)
    payload = {
        "room_type": "storage",
        "material": "tomlesdrev_ldsp",
        "modules": [{
            "type": "penal", "width": 1000, "height": 2550, "depth": 450,
            "doors": 2, "drawers": 0, "shelves": 5, "opening": "hinged",
        }],
    }
    response = client.post("/api/sales/estimate", json=payload)
    assert response.status_code == 200
    assert "Внутренняя смета" in response.text
    assert "Закупочная спецификация" in response.text
    assert "Себестоимость" in response.text
    assert "Не передавать клиенту" in response.text
