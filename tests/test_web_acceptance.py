"""Web-приёмка привязана к конкретному заказу и версии снимка."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services.bazis_order_registry import load_registry
from app.web.server import app

client = TestClient(app)


def _base_snapshot() -> dict:
    registry = load_registry()
    return next(
        item for item in registry["snapshots"]
        if item["tier"] == "base" and item["kind"] == "confirmed"
    )


def test_acceptance_page_has_order_and_snapshot_sections():
    snapshot = _base_snapshot()
    page = client.get(
        f"/orders/{snapshot['order_id']}/snapshots/"
        f"{snapshot['snapshot_id']}/acceptance"
    )
    assert page.status_code == 200
    for section in (
        "Геометрия", "Деталировка", "Раскрой", "Закупка",
        "Себестоимость", "Прибыль", "Визуализация",
        "Блокирующие замечания",
    ):
        assert section in page.text
    assert snapshot["order_id"] in page.text
    assert snapshot["snapshot_id"][:12] in page.text
    assert "production_verified=false" in page.text
    assert "Заказ не подтверждён" in page.text


def test_acceptance_is_bound_to_order_and_snapshot_id():
    registry = client.get(
        "/api/orders/REAL-KITCHEN-02/snapshots"
    )
    assert registry.status_code == 200
    order = registry.json()
    assert order["latest_version"] == 4
    assert len(order["snapshots"]) == 3
    base = _base_snapshot()
    response = client.get(
        f"/api/orders/{base['order_id']}/snapshots/"
        f"{base['snapshot_id']}/acceptance"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["order_id"] == base["order_id"]
    assert data["snapshot_id"] == base["snapshot_id"]
    assert data["order_version"] == 4
    assert data["tier"] == "base"
    assert data["production_verified"] is False
    assert data["status"] == "blocked"
    assert data["blocking_count"] == len(data["blocking_issues"])
    codes = {item["code"] for item in data["blocking_issues"]}
    assert "purchase_incomplete" in codes
    assert "technologist_acceptance_pending" in codes
    assert data["geometry"]["total_panels"] == 107
    assert len(data["geometry"]["modules"]) == 8
    assert data["detailing"]["panel_count"] > 0
    assert data["cutting"]["total_sheets"] > 0
    assert data["procurement"]["lines"]
    assert data["procurement"]["missing"]
    assert data["procurement"]["purchase_confirmed"] <= (
        data["procurement"]["purchase_known"]
    )
    assert data["visualization"]["available_assets"]


def test_unknown_snapshot_is_404_and_other_snapshot_differs():
    base = _base_snapshot()
    missing = client.get(
        f"/api/orders/{base['order_id']}/snapshots/deadbeef/acceptance"
    )
    assert missing.status_code == 404
    registry = load_registry()
    standard = next(
        item for item in registry["snapshots"]
        if item["tier"] == "standard" and item["kind"] == "confirmed"
    )
    data = client.get(
        f"/api/orders/{standard['order_id']}/snapshots/"
        f"{standard['snapshot_id']}/acceptance"
    ).json()
    assert data["snapshot_id"] == standard["snapshot_id"]
    assert data["tier_name"] == "Премиум"
    assert data["procurement"]["purchase_known"] > 0


def test_acceptance_visual_and_asset_endpoints():
    base = _base_snapshot()
    prefix = (
        f"/api/orders/{base['order_id']}/snapshots/"
        f"{base['snapshot_id']}/acceptance"
    )
    visual = client.get(prefix + "/visual")
    assert visual.status_code == 200
    assert "image/svg+xml" in visual.headers["content-type"]
    for name in ("preview", "b3d", "blend", "snapshot"):
        asset = client.get(prefix + f"/asset/{name}")
        assert asset.status_code == 200, name
        assert len(asset.content) > 0
    snapshot = client.get(prefix + "/asset/snapshot")
    assert snapshot.json()["snapshot_hash"] == base["snapshot_id"]


def test_legacy_acceptance_route_still_resolves_explicit_snapshot():
    base = _base_snapshot()
    response = client.get(
        "/api/working-library/acceptance",
        params={
            "order_id": base["order_id"],
            "snapshot_id": base["snapshot_id"][:12],
        },
    )
    assert response.status_code == 200
    assert response.json()["snapshot_id"] == base["snapshot_id"]
