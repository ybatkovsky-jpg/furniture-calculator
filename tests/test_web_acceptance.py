"""Web-интерфейс итоговой приёмки заказа REAL-KITCHEN-02."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.web.server import app

client = TestClient(app)


def test_acceptance_page_has_all_sections():
    page = client.get("/working-library/acceptance")
    assert page.status_code == 200
    for section in (
        "Геометрия",
        "Деталировка",
        "Раскрой",
        "Закупка",
        "Себестоимость",
        "Прибыль",
        "Визуализация",
        "Блокирующие замечания",
    ):
        assert section in page.text
    assert "production_verified=false" in page.text
    assert "Заказ не подтверждён" in page.text
    assert "Стандарт" in page.text
    assert "U3" in page.text


def test_acceptance_api_returns_geometry_detailing_and_blockers():
    response = client.get("/api/working-library/acceptance?tier=base")
    assert response.status_code == 200
    data = response.json()
    assert data["project"] == "REAL-KITCHEN-02"
    assert data["version"] == 4
    assert data["tier"] == "base"
    assert data["production_verified"] is False
    assert data["status"] == "blocked"
    assert data["blocking_count"] == len(data["blocking_issues"])
    assert data["blocking_issues"]
    codes = {item["code"] for item in data["blocking_issues"]}
    assert "technologist_acceptance_pending" in codes
    assert "purchase_incomplete" in codes
    assert data["geometry"]["total_panels"] == 107
    assert len(data["geometry"]["modules"]) == 8
    assert data["detailing"]["panel_count"] > 0
    assert data["detailing"]["products"]
    assert data["cutting"]["total_sheets"] > 0
    assert data["cutting"]["nesting"]
    assert data["procurement"]["lines"]
    assert data["procurement"]["missing"]
    assert data["procurement"]["purchase_confirmed"] <= (
        data["procurement"]["purchase_known"]
    )
    # Альтернативный сценарий показывает альтернативные цены отдельно.
    alt = data["alternative_scenario"]
    assert alt["available"] is True
    assert alt["purchase_alternative"] > 0
    assert alt["complete"] is False


def test_acceptance_visual_and_asset_endpoints():
    visual = client.get("/api/working-library/acceptance/visual/base")
    assert visual.status_code == 200
    assert "image/svg+xml" in visual.headers["content-type"]
    preview = client.get("/api/working-library/acceptance/asset/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/")
    b3d = client.get("/api/working-library/acceptance/asset/b3d")
    assert b3d.status_code == 200
    assert len(b3d.content) > 100_000
    blend = client.get("/api/working-library/acceptance/asset/blend")
    assert blend.status_code == 200
    assert blend.content[:7] == b"BLENDER"
    pdf = client.get("/api/working-library/acceptance/asset/u3-pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"


def test_acceptance_tier_switching_keeps_articles_and_blocking():
    standard = client.get(
        "/api/working-library/acceptance?tier=standard"
    ).json()
    assert standard["tier_name"] == "Премиум"
    assert standard["status"] == "blocked"
    assert standard["blocking_issues"]
    assert standard["procurement"]["purchase_known"] >= (
        standard["procurement"]["purchase_confirmed"]
    )
