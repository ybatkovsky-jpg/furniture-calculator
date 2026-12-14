"""STO-05: доступ к веб-расчётам только владельцу."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.web import server


@pytest.fixture(autouse=True)
def _two_managers(monkeypatch):
    monkeypatch.setattr(
        server.settings,
        "web_managers",
        json.dumps({"alice": "token-alice", "bob": "token-bob"}),
    )
    monkeypatch.setattr(server.settings, "web_manager_token", "")
    monkeypatch.setattr(server.settings, "web_session_secret", "quote-test-secret")
    server.QUOTES.clear()
    yield
    server.QUOTES.clear()


def login(token: str) -> TestClient:
    client = TestClient(server.app)
    response = client.post("/api/session", json={"token": token})
    assert response.status_code == 200
    return client


def _quote(owner: str) -> dict:
    return {
        "owner": owner,
        "modules": [],
        "validation": {},
        "quote": {"totals": {}, "approval": {}},
    }


def test_other_manager_cannot_read_quote() -> None:
    server.QUOTES["q-alice"] = _quote("alice")
    alice = login("token-alice")
    bob = login("token-bob")

    assert alice.get("/api/quotes/q-alice/versions").status_code == 200
    assert bob.get("/api/quotes/q-alice/versions").status_code == 403
    assert alice.get("/api/quotes/q-alice/approval").status_code == 200
    assert bob.get("/api/quotes/q-alice/approval").status_code == 403
    assert alice.get("/confirmation/q-alice").status_code == 200
    assert bob.get("/confirmation/q-alice").status_code == 403


def test_other_manager_cannot_approve_or_recalc() -> None:
    server.QUOTES["q-alice"] = _quote("alice")
    bob = login("token-bob")

    assert bob.post("/api/quotes/q-alice/approve", json={}).status_code == 403
    assert bob.post("/api/recalc/q-alice", json={"modules": []}).status_code == 403
    assert bob.get("/api/excel/q-alice").status_code == 403


def test_unauthenticated_quote_is_rejected() -> None:
    server.QUOTES["q-alice"] = _quote("alice")
    client = TestClient(server.app)
    assert client.get("/api/quotes/q-alice/versions").status_code == 401
    assert client.get("/confirmation/q-alice").status_code == 401
