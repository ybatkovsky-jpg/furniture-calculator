"""Заказной сценарий в основной Web-панели."""

from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.web.server import app


def _payload() -> dict:
    return {
        "customer": {"id": "C1", "name": "Клиент"},
        "property": {"id": "P1", "address": "Объект"},
        "rooms": [{"id": "R1", "name": "Кухня"}],
        "products": [
            {"id": "P01", "name": "Тумба", "room": "Кухня", "material": 6650,
             "edge": 519, "facade": 5130, "hardware": 1604, "countertop": 1105},
            {"id": "P02", "name": "Шкаф", "room": "Спальня", "material": 6650,
             "edge": 519, "facade": 5130, "hardware": 1604, "countertop": 1105},
        ],
        "trips": 1,
    }


def test_main_web_order_save_reopen_versions_excel(tmp_path: Path) -> None:
    client = TestClient(app)
    oid = "itg-order-1"
    saved = client.post(f"/api/orders/{oid}", json=_payload())
    assert saved.status_code == 200, saved.text
    totals = saved.json()["totals"]
    assert totals["products"][0]["name"] == "Тумба"
    reopened = client.get(f"/api/orders/{oid}")
    assert reopened.status_code == 200
    assert reopened.json()["totals"]["final_cash"] == totals["final_cash"]
    versions = client.get(f"/api/orders/{oid}/versions").json()["versions"]
    assert versions and versions[-1]["policy_version"]
    kp = client.get(f"/api/orders/{oid}/kp")
    assert kp.status_code == 200 and "ИТОГО" in kp.json()["markdown"]
    excel = client.get(f"/api/orders/{oid}/excel")
    assert excel.status_code == 200
    path = tmp_path / "order.xlsx"
    path.write_bytes(excel.content)
    wb = load_workbook(path, data_only=True)
    assert wb.active.title == "Заказ"


def test_main_web_orders_isolated() -> None:
    client = TestClient(app)
    client.post("/api/orders/iso-A", json=_payload())
    payload = _payload(); payload["products"] = payload["products"][:1]
    client.post("/api/orders/iso-B", json=payload)
    assert len(client.get("/api/orders/iso-A").json()["totals"]["products"]) == 2
    assert len(client.get("/api/orders/iso-B").json()["totals"]["products"]) == 1


def test_approved_kp_is_frozen() -> None:
    client = TestClient(app)
    oid = "itg-frozen-1"
    client.post(f"/api/orders/{oid}", json=_payload())
    first = client.get(f"/api/orders/{oid}/kp").json()["markdown"]
    approved = client.post(f"/api/orders/{oid}/approve", json={"version": 1})
    assert approved.status_code == 200
    assert approved.json()["approval"]["kp"] == first
    changed = _payload(); changed["products"][0]["material"] += 1000
    changed["expected_version"] = 1
    client.post(f"/api/orders/{oid}", json=changed)
    frozen = client.get(f"/api/orders/{oid}/kp").json()
    assert frozen["frozen"] is True
    assert frozen["markdown"] == first


def test_approve_old_version_and_excel_use_saved_snapshot(monkeypatch, tmp_path: Path) -> None:
    """STO-01/CORE-03: утверждается конкретная версия, документы — из неё."""
    client = TestClient(app)
    oid = "itg-frozen-old"
    assert client.post(f"/api/orders/{oid}", json=_payload()).status_code == 200
    first = client.get(f"/api/orders/{oid}/kp").json()["markdown"]

    changed = _payload(); changed["products"][0]["material"] += 1000
    changed["expected_version"] = 1
    assert client.post(f"/api/orders/{oid}", json=changed).status_code == 200

    # Утверждаем старую версию 1, хотя текущая — 2.
    approved = client.post(f"/api/orders/{oid}/approve", json={"version": 1})
    assert approved.status_code == 200, approved.text
    approval = approved.json()["approval"]
    assert approval["version_no"] == 1
    assert approval["kp"] == first

    frozen = client.get(f"/api/orders/{oid}/kp").json()
    assert frozen["frozen"] is True and frozen["markdown"] == first

    captured = {}

    def fake_write(calc, path):
        captured["final_cash"] = calc.final_cash
        path.write_bytes(b"xlsx")
        return path

    monkeypatch.setattr("app.web.server.write_excel", fake_write)
    assert client.get(f"/api/orders/{oid}/excel").status_code == 200
    assert captured["final_cash"] == approval["totals"]["final_cash"]

    # Нельзя утвердить несуществующую версию и нельзя без номера версии.
    assert client.post(f"/api/orders/{oid}/approve", json={"version": 99}).status_code == 404
    assert client.post(f"/api/orders/{oid}/approve", json={}).status_code == 400
