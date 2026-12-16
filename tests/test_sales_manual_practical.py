"""Параметрический калькулятор: внешние параметры, текст и цены прайса."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app.services.sales_manual_order import (
    build_modules,
    estimate_manual_order,
    parse_order_text,
)
from app.services import sales_manual_order as manual_order
from app.web.server import app

client = TestClient(app)


def test_natural_language_order_becomes_structured_parameters():
    parsed = parse_order_text(
        "кухня 3000x2550, глубина 560; "
        "5 нижних по 600 с 2 дверями; "
        "5 верхних по 600 с 1 дверью; "
        "2 пенала по 600 с 2 дверями; "
        "материал LAMARTY; пожелание: без ручек"
    )
    assert parsed["room_type"] == "kitchen"
    assert parsed["material"] == "lamarty_evogloss"
    overall = parsed["overall"]
    assert overall["width"] == 3000
    assert overall["height"] == 2550
    assert overall["lower_count"] == 5
    assert overall["lower_width"] == 600
    assert overall["doors_lower"] == 2
    assert overall["upper_count"] == 5
    assert overall["penal_count"] == 2
    assert parsed["special_wishes"] == "без ручек"
    assert len(parsed["modules"]) == 12
    assert parsed["modules"][0]["doors"] == 2


def test_overall_dimensions_build_carcasses_and_leave_filling_to_rules():
    modules, room_type = build_modules({
        "room_type": "kitchen",
        "overall": {
            "width": 3000, "height": 2550,
            "lower_count": 5, "lower_width": 600, "lower_height": 820,
            "lower_depth": 560, "upper_count": 5, "upper_width": 600,
            "upper_height": 720, "upper_depth": 350,
            "penal_count": 2, "penal_width": 600,
            "penal_height": 2100, "penal_depth": 560,
            "doors_lower": 1, "doors_upper": 1, "doors_penal": 2,
        },
    })
    assert room_type == "kitchen"
    assert len(modules) == 12
    assert [m["height_mm"] for m in modules[:5]] == [820] * 5
    assert [m["height_mm"] for m in modules[5:10]] == [720] * 5
    assert len([m for m in modules if m["kind"] == "penal"]) == 2
    # Полки не подменяются нулём: их предложит filling по правилам компании.
    assert all("shelves" not in module for module in modules)


def test_manual_calculator_uses_current_price_list_prices(price_database):
    result = estimate_manual_order({
        "room_type": "kitchen",
        "material": "lamarty_evogloss",
        "overall": {
            "width": 1200,
            "lower_count": 2, "lower_width": 600, "lower_height": 820,
            "lower_depth": 560,
            "upper_count": 0, "penal_count": 0,
            "doors_lower": 1,
        },
    })
    assert result["price_source"] == "current_price_list"
    variant = result["variants"]["standard"]
    connection = sqlite3.connect(price_database)
    try:
        db_price = connection.execute(
            "select unit_price from price_items where id = ?",
            (variant["materials_used"]["ldsp"]["id"],),
        ).fetchone()[0]
    finally:
        connection.close()
    assert variant["materials_used"]["ldsp"]["price"] == db_price
    assert variant["lines"]
    assert variant["lines_match"] is True
    assert all(
        line["unit_price"] > 0 for line in variant["lines"]
    )


def test_parse_text_and_params_endpoints_work(price_database):
    parsed = client.post("/api/sales/parse-text", json={
        "text": "кухня 1800x2550; 3 нижних по 600 с 1 дверью",
    })
    assert parsed.status_code == 200, parsed.text
    assert len(parsed.json()["modules"]) == 3
    params = client.post("/api/sales/params", json={
        "room_type": "storage",
        "overall": {
            "width": 1000, "penal_count": 1, "penal_width": 1000,
            "penal_height": 2550, "penal_depth": 450, "doors_penal": 2,
        },
    })
    assert params.status_code == 200, params.text
    assert params.json()["modules"][0]["type"] == "penal"


def test_sales_page_has_text_and_voice_ready_controls():
    response = client.get("/sales")
    assert response.status_code == 200
    body = response.text
    for marker in (
        "order_text", "parseText", "startVoiceInput", "SpeechRecognition",
        "o_lower_count", "special_wishes", "buildFromOverall",
    ):
        assert marker in body


def test_drawer_catalog_price_is_refreshed_from_current_price_list(monkeypatch):
    original = manual_order._current_hardware_catalog()
    row = next(
        item for item in original["rows"]
        if item.get("category") == "Ящики"
        and item.get("is_complete_kit")
    )
    monkeypatch.setattr(
        manual_order,
        "_price_rows",
        lambda: [{
            "id": row["id"],
            "name": row["name"],
            "unit_price": 12345.0,
            "price_unit": row.get("unit") or "шт",
            "sku": row.get("article") or "",
        }],
    )
    refreshed = manual_order._current_hardware_catalog()
    target = next(
        item for item in refreshed["rows"] if item["id"] == row["id"]
    )
    assert target["unit_price"] == 12345.0
    assert "current" in target["source"]
