"""Fail-closed утверждение сметы, КП из снимка и защита веб-слоя."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app.services.quote_approval import ApprovalError
from app.web.server import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, price_database):
    from app.web import server

    async def no_status(project_id, status):
        return False

    async def no_version(*args, **kwargs):
        return None

    async def fake_put(quote_id, data):
        server.QUOTES[quote_id] = data

    monkeypatch.setattr(server, "set_project_status", no_status)
    monkeypatch.setattr(server, "save_web_quote_version", no_version)
    monkeypatch.setattr(server, "_put_quote", fake_put)


def _quote(modules=None, *, policy_status: str | None = None) -> dict:
    from app.domain.estimate import PriceCatalog
    from app.services.calc_engine import calculate_full_cost
    from app.services.calculation_persist import quote_from_result
    from tests.test_kp_variants import MODULES, catalog

    price_book = {
        "hdf": 1380,
        "confirmat": 2,
        "adjustable_feet": 50,
        "plinth": 1500,
        "edge_mdf_1mm": 41,
        "countertop": 12320,
        "wall_mount": 120,
        "drawers_internal": 1200,
    }
    materials = {
        "ldsp": {"id": 1, "name": "EGGER", "price": 6650, "price_unit": "лист"},
        "facades": {"id": 6, "name": "IVEGO", "price": 3900, "price_unit": "м²"},
        "edge": {"id": 4, "name": "EXTRAVERT", "price": 18},
    }
    hardware = {
        "hinges": {"id": 9, "name": "Петля", "price": 200},
        "drawers": {"id": 12, "name": "Ящик", "price": 1656},
        "handles": {"id": 20, "name": "Ручка", "price": 550},
    }
    settings = {"policy_status": policy_status} if policy_status else None
    result = calculate_full_cost(
        modules or MODULES,
        materials,
        hardware,
        [],
        zone_type="Кухня",
        price_book=price_book,
        settings=settings,
    )
    return quote_from_result(
        result, reason="test", price_catalog=PriceCatalog()
    )


@pytest.fixture
def synthetic_variants(monkeypatch):
    from app.services import quote_approval
    from tests.test_kp_variants import build_variants, catalog

    monkeypatch.setattr(
        quote_approval,
        "build_variants",
        lambda mods, **kwargs: build_variants(
            mods, **{**kwargs, "catalog": catalog()}
        ),
    )


def _approve(quote_id="quote-1", **payload) -> tuple[int, dict]:
    from app.web import server
    from tests.test_kp_variants import MODULES

    server.QUOTES[quote_id] = {
        "quote": _quote(MODULES),
        "modules": MODULES,
        "validation": {},
        "zone": "Кухня",
        "image": None,
    }
    response = client.post(
        f"/api/quotes/{quote_id}/approve",
        json={"approved_by": "manager", **payload},
    )
    return response.status_code, response.json()


def test_approval_records_variants_and_hash(synthetic_variants) -> None:
    status, data = _approve()

    assert status == 200
    assert data["approval"]["quote_hash"]
    assert len(data["variants"]) == 3
    assert {row["tier"] for row in data["variants"]} == {"standard", "premium", "vip"}


def test_approval_blocked_when_price_missing(synthetic_variants, monkeypatch) -> None:
    from app.services import quote_approval
    from app.web import server
    from tests.test_kp_variants import MODULES

    quote = _quote(MODULES)
    for line in quote["lines"]:
        if line["kind"] == "ldsp":
            line["unit_price"] = 0.0
            line["amount"] = 0.0
            line["price_source"] = "missing"
    server.QUOTES["bad-price"] = {
        "quote": quote,
        "modules": MODULES,
        "validation": {},
        "zone": "Кухня",
        "image": None,
    }
    monkeypatch.setattr(
        quote_approval,
        "build_variants",
        lambda *args, **kwargs: pytest.fail("варианты не должны считаться"),
    )
    response = client.post("/api/quotes/bad-price/approve", json={})

    assert response.status_code == 409
    assert any("цена не задана" in reason for reason in response.json()["reasons"])


def test_approval_blocked_for_draft_policy(synthetic_variants) -> None:
    from app.web import server
    from tests.test_kp_variants import MODULES

    server.QUOTES["draft"] = {
        "quote": _quote(MODULES, policy_status="draft"),
        "modules": MODULES,
        "zone": "Кухня",
    }
    response = client.post("/api/quotes/draft/approve", json={})

    assert response.status_code == 409
    assert any("не утверждена" in reason for reason in response.json()["reasons"])


def test_kp_refuses_changed_quote_after_approval(synthetic_variants) -> None:
    from app.web import server

    status, _ = _approve("changed")
    assert status == 200
    # Меняем смету в обход утверждения (как это делал бы новый прайс/правка),
    # строки остаются внутренне согласованными — ловить должен хэш.
    quote = server.QUOTES["changed"]["quote"]
    line = quote["lines"][0]
    line["unit_price"] = float(line["unit_price"]) + 100
    line["amount"] = round(line["quantity"] * line["unit_price"], 2)
    quote["totals"]["cost_price"] = float(quote["totals"]["cost_price"]) + 100

    response = client.post(
        "/api/kp/changed",
        data={"payload": '{"variants": ["Стандарт"]}'},
    )

    assert response.status_code in {409, 400}
    assert "изменилась" in response.json()["detail"] or "проверку" in response.json()["detail"]


def test_kp_refuses_options_different_from_approved(synthetic_variants) -> None:
    status, _ = _approve("options")
    assert status == 200

    response = client.post(
        "/api/kp/options",
        data={
            "payload": '{"variants": ["Стандарт"], "options": {"led": true}}'
        },
    )

    assert response.status_code == 409
    assert "Опции" in response.json()["detail"]


def test_kp_uses_approved_variants_not_live_prices(synthetic_variants, monkeypatch) -> None:
    from app.services import quote_approval

    status, data = _approve("snapshot")
    assert status == 200
    approved_price = data["variants"][0]["final_cash"]

    # Живой прайс «подешевел»: повторный расчёт вернул бы другую цену.
    monkeypatch.setattr(
        quote_approval,
        "build_variants",
        lambda *args, **kwargs: pytest.fail("КП не должно пересчитываться"),
    )
    response = client.post(
        "/api/kp/snapshot",
        json={"variants": [data["variants"][0]["name"]]},
    )
    assert response.status_code == 200
    assert approved_price > 0


def test_recalc_drops_previous_approval(synthetic_variants) -> None:
    from app.web import server

    status, _ = _approve("recalc")
    assert status == 200
    modules = [
        {
            "type": "lower_base",
            "width": 600,
            "depth": 560,
            "height": 820,
            "quantity": 1,
            "shelves": 2,
            "facades": {"count": 1},
            "drawers": {"count": 0},
        }
    ]
    response = client.post("/api/recalc/recalc", json={"modules": modules})

    assert response.status_code == 200
    assert "approval" not in server.QUOTES["recalc"]["quote"]
    kp = client.post("/api/kp/recalc", json={"variants": ["Стандарт"]})
    assert kp.status_code == 409


def test_recalc_preserves_module_fields(synthetic_variants) -> None:
    from app.web import server

    status, _ = _approve("fields")
    assert status == 200
    modules = [
        {
            "type": "wardrobe",
            "width": 1200,
            "depth": 600,
            "height": 2400,
            "quantity": 1,
            "shelves": 4,
            "partitions": 1,
            "has_plinth": True,
            "plinth_height": 120,
            "door_system": "sliding",
            "handle_mode": "gola",
            "facades": {"count": 2, "type": "sliding"},
            "drawers": {"count": 0},
        }
    ]
    response = client.post("/api/recalc/fields", json={"modules": modules})

    assert response.status_code == 200
    stored = server.QUOTES["fields"]["modules"][0]
    assert stored["shelves"] == 4
    assert stored["partitions"] == 1
    assert stored["has_plinth"] is True
    assert stored["plinth_height"] == 120
    assert stored["door_system"] == "sliding"
    assert stored["handle_mode"] == "gola"
    assert stored["facades"]["type"] == "sliding"


def test_recalc_rejects_unknown_option_key(synthetic_variants) -> None:
    _approve("unknown-option")
    response = client.post(
        "/api/recalc/unknown-option",
        json={
            "modules": [
                {"type": "lower_base", "width": 600, "depth": 560, "height": 820}
            ],
            "materials": {"gold": {"id": 1}},
        },
    )
    assert response.status_code == 400


def test_discount_above_policy_is_rejected(synthetic_variants) -> None:
    status, data = _approve("discount", discount=50)

    assert status == 400
    assert "потолка" in data["detail"]


def test_negative_discount_is_rejected(synthetic_variants) -> None:
    status, data = _approve("negative", discount=-10)

    assert status == 400
    assert "отрицательной" in data["detail"]


def test_upload_size_limit_returns_413(monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server.settings, "import_max_image_mb", 1)
    payload = b"x" * (1024 * 1024 + 10)
    response = client.post(
        "/api/analyze",
        files={"file": ("big.png", io.BytesIO(payload), "image/png")},
    )
    assert response.status_code == 413


def test_production_without_token_fails_closed(monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server.settings, "web_manager_token", "")
    monkeypatch.setattr(server.settings, "environment", "prod")
    with pytest.raises(RuntimeError, match="WEB_MANAGER_TOKEN"):
        server.validate_web_startup()

    response = client.get("/api/quotes/any/versions")
    assert response.status_code == 503


def test_approved_variants_reject_unknown_name(synthetic_variants) -> None:
    status, _ = _approve("names")
    assert status == 200
    response = client.post(
        "/api/kp/names",
        data={"payload": '{"variants": ["Несуществующий вариант"]}'},
    )
    assert response.status_code == 400


def test_approval_error_is_exception_with_status() -> None:
    error = ApprovalError("нет", status_code=409, details=["a"])
    assert error.status_code == 409
    assert error.as_dict() == {"detail": "нет", "reasons": ["a"]}


