"""SEC-01/SEC-02: владелец заказа из аутентифицированной сессии, не из заголовка."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.web import server


def payload(name: str = "Тумба") -> dict:
    return {
        "customer": {"id": "C1", "name": "Клиент"},
        "property": {"id": "P1", "address": "Объект"},
        "products": [
            {"id": "P01", "name": name, "room": "Кухня", "material": 6650,
             "edge": 519, "facade": 5130, "hardware": 1604, "countertop": 1105},
        ],
        "trips": 1,
    }


@pytest.fixture(autouse=True)
def _two_managers(monkeypatch):
    monkeypatch.setattr(
        server.settings,
        "web_managers",
        json.dumps({"alice": "token-alice", "bob": "token-bob"}),
    )
    monkeypatch.setattr(server.settings, "web_manager_token", "")
    monkeypatch.setattr(server.settings, "web_session_secret", "test-session-secret")
    yield


def login(token: str) -> TestClient:
    client = TestClient(server.app)
    response = client.post("/api/session", json={"token": token})
    assert response.status_code == 200, response.text
    assert response.json()["manager"] in {"alice", "bob"}
    return client


def test_session_login_and_identity() -> None:
    alice = login("token-alice")
    assert alice.get("/api/session").json()["manager"] == "alice"


def test_wrong_token_rejected() -> None:
    client = TestClient(server.app)
    response = client.post("/api/session", json={"token": "wrong"})
    assert response.status_code == 401


def test_unauthenticated_api_is_rejected() -> None:
    client = TestClient(server.app)
    assert client.get("/api/orders").status_code == 401
    assert client.post("/api/orders/x", json=payload()).status_code == 401


def test_owner_cannot_be_spoofed_by_header() -> None:
    alice = login("token-alice")
    headers = {"X-Client-Id": "bob"}
    created = alice.post("/api/orders/sec01-header", json=payload(), headers=headers)
    assert created.status_code == 200, created.text
    stored = alice.get("/api/orders/sec01-header").json()["stored"]
    assert stored["owner"] == "alice"

    bob = login("token-bob")
    assert bob.get("/api/orders/sec01-header").status_code == 403


def test_other_manager_cannot_read_or_overwrite() -> None:
    alice = login("token-alice")
    assert alice.post("/api/orders/sec01-alice", json=payload()).status_code == 200

    bob = login("token-bob")
    assert bob.get("/api/orders/sec01-alice").status_code == 403
    changed = payload("ПЕРЕЗАПИСАНО")
    assert bob.post("/api/orders/sec01-alice", json=changed).status_code == 403

    # Заказ не изменился и остался у alice.
    reopened = alice.get("/api/orders/sec01-alice")
    assert reopened.status_code == 200
    assert reopened.json()["stored"]["owner"] == "alice"
    assert reopened.json()["stored"]["products"][0]["name"] == "Тумба"

    assert all(
        row["id"] != "sec01-alice" for row in bob.get("/api/orders").json()["orders"]
    )


def test_owner_can_update_own_order() -> None:
    alice = login("token-alice")
    assert alice.post("/api/orders/sec01-own", json=payload()).status_code == 200
    changed = payload("Тумба 650")
    changed["expected_version"] = 1
    assert alice.post("/api/orders/sec01-own", json=changed).status_code == 200
    stored = alice.get("/api/orders/sec01-own").json()["stored"]
    assert stored["products"][0]["name"] == "Тумба 650"
    assert stored["owner"] == "alice"


def test_tampered_session_cookie_is_rejected() -> None:
    alice = login("token-alice")
    cookie = alice.cookies.get("fc_manager")
    assert cookie
    tampered = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
    alice.cookies.set("fc_manager", tampered)
    assert alice.get("/api/session").status_code == 401


def test_approval_records_authenticated_manager() -> None:
    alice = login("token-alice")
    assert alice.post("/api/orders/sec01-approve", json=payload()).status_code == 200
    approved = alice.post("/api/orders/sec01-approve/approve", json={"version": 1})
    assert approved.status_code == 200, approved.text
    assert approved.json()["approval"]["approved_by"] == "alice"
