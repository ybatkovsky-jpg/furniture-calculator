"""Минимальный ручной Web-ввод: страница и три варианта расчёта."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.web.server import app

client = TestClient(app)


def test_sales_manual_page_has_required_inputs():
    response = client.get("/sales")
    assert response.status_code == 200
    body = response.text
    for marker in (
        "room_type", "material", "type", "width", "height", "depth",
        "doors", "drawers", "drawer_stack_height", "shelves", "opening",
    ):
        assert marker in body
    assert "timer" in body


def test_sales_manual_api_returns_three_variants(price_database):
    response = client.post("/api/sales/quote", json={
        "room_type": "kitchen",
        "material": "lamarty_evogloss",
        "modules": [{
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "doors": 2, "drawers": 0, "open_sections": 0, "shelves": 1,
            "opening": "hinged",
        }],
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert set(data["variants"]) == {"standard", "premium", "vip"}
    assert data["modules"]
    for key in ("standard", "premium", "vip"):
        variant = data["variants"][key]
        assert variant["label"] in {"Стандарт", "Премиум", "VIP"}
        assert variant["cost_price"] > 0
        assert variant["final_cash"] > 0
        assert variant["lines"]
        assert variant["lines_match"] is True
        assert "purpose_counts" in variant
        assert "unresolved" in variant


def test_sales_manual_api_validates_dimensions(price_database):
    response = client.post("/api/sales/quote", json={
        "room_type": "kitchen",
        "modules": [{
            "type": "lower_base", "width": 0, "height": 820, "depth": 560,
            "doors": 2,
        }],
    })
    assert response.status_code == 400


def test_recognition_ui_exposes_dimensions_and_calculator_handoff():
    checks = {
        "/": (
            "dim_width", "dim_height", "dim_depth", "reprocess-draft",
            "to-calculator", "pro100-card", "runPro100Estimate",
        ),
        "/recognition-diagnostics": ("rp_width", "rp_height", "rp_depth", "reprocessRun"),
        "/sales": ("salesDraftModules",),
    }
    for path, markers in checks.items():
        response = client.get(path)
        assert response.status_code == 200, path
        for marker in markers:
            assert marker in response.text, (path, marker)


def test_all_pages_have_navigation_and_manual_has_home_link():
    client = TestClient(app)
    for path in (
        "/",
        "/sales",
        "/recognition-workbench",
        "/recognition-diagnostics",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        body = response.text
        for href in (
            'href="/"',
            'href="/sales"',
            'href="/recognition-workbench"',
            'href="/recognition-diagnostics"',
        ):
            assert href in body, (path, href)
    sales = client.get("/sales").text
    assert "← На главную" in sales
    root = client.get("/").text
    for label in (
        "Ручной калькулятор",
        "Распознавание корпусов",
        "Диагностика распознавания",
    ):
        assert label in root
