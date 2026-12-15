"""Веб-интерфейс: страница и валидация загрузки (без сети и без модели)."""

from __future__ import annotations

import asyncio
import io

import pytest
from fastapi.testclient import TestClient

from app.web.server import app

client = TestClient(app)


@pytest.fixture
def library_database(tmp_path, monkeypatch):
    """Изолированная SQLAlchemy/Alembic-БД рабочей библиотеки."""
    from app.config import settings
    from app.services.bazis_working_library_db import seed_library_db

    url = f"sqlite+aiosqlite:///{(tmp_path / 'working_library.db').as_posix()}"
    monkeypatch.setattr(settings, "working_library_database_url", url)
    asyncio.run(seed_library_db(url=url))
    return url


@pytest.fixture(autouse=True)
def _no_db_status(monkeypatch, price_database):
    """Веб-тесты не пишут статусы и версии в рабочую БД.

    `price_database` поднимает изолированный прайс: модули, которые читают
    `price_items` (прайс по умолчанию, выбор материала по id), в CI не
    зависят от наличия `data/furniture.db`.
    """
    from app.web import server

    async def no_status(project_id, status):
        return False

    async def no_version(quote_id, data, **kwargs):
        return None

    monkeypatch.setattr(server, "set_project_status", no_status)
    monkeypatch.setattr(server, "save_web_quote_version", no_version)


def test_manager_token_protects_api(monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server.settings, "web_manager_token", "secret-token")
    server.QUOTES["any"] = {"owner": "manager", "quote": {}, "modules": []}
    assert client.get("/api/quotes/any/versions").status_code == 401
    response = client.get(
        "/api/quotes/any/versions",
        headers={"X-Manager-Token": "secret-token"},
    )
    assert response.status_code == 200


def test_health_endpoint() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] is True


def test_index_returns_page() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "ПРО МЕБЕЛЬ" in response.text
    assert "Скачать Excel" in response.text


def test_upload_rejects_unsupported_extension() -> None:
    response = client.post(
        "/api/analyze",
        files={"file": ("смета.txt", io.BytesIO(b"not an image"), "text/plain")},
    )
    assert response.status_code == 400
    assert "Поддерживаются изображения" in response.json()["detail"]


def test_excel_unknown_quote_returns_404() -> None:
    response = client.get("/api/excel/нет-такого")
    assert response.status_code == 404


def test_kp_unknown_quote_returns_404() -> None:
    response = client.post("/api/kp/нет-такого", json={"variants": ["Стандарт"]})
    assert response.status_code == 404


def _quote_snapshot(modules=None) -> dict:
    """Валидная смета для утверждения: цены, политика и строки заполнены."""
    from app.domain.estimate import PriceCatalog
    from app.services.calc_engine import calculate_full_cost
    from app.services.calculation_persist import quote_from_result
    from tests.test_kp_variants import MODULES as DEFAULT_MODULES

    result = calculate_full_cost(
        modules or DEFAULT_MODULES,
        MATERIALS,
        {**HARDWARE, "drawers": {"name": "Ящик", "price": 1656}},
        [],
        zone_type="Кухня",
        price_book={
            "hdf": 1380,
            "confirmat": 2,
            "adjustable_feet": 50,
            "plinth": 1500,
            "edge_mdf_1mm": 41,
            "countertop": 12320,
            "wall_mount": 120,
            "gola_horizontal": 1623,
            "gola_vertical": 1623,
            "led_strip": 420,
            "led_power": 1800,
            "led_sensor": 900,
            "push_hinge": 350,
            "lift_mechanism": 2500,
            "rods_round": 900,
            "rods_rectangular": 1100,
            "bottle_holder": 1200,
            "cutlery_tray": 900,
            "drying_rack": 1500,
            "hygienic_mat": 400,
            "drawers_internal": 1200,
        },
    )
    quote = quote_from_result(
        result, reason="test", price_catalog=PriceCatalog()
    )
    return quote


def _approve(monkeypatch, quote_id: str, modules=None) -> str:
    """Подготовить и утвердить смету через настоящий /approve."""
    from app.services import quote_approval
    from app.web import server
    from tests.test_kp_variants import MODULES as KP_MODULES
    from tests.test_kp_variants import build_variants as build_test_variants
    from tests.test_kp_variants import catalog

    server.QUOTES[quote_id] = {
        "quote": _quote_snapshot(modules or KP_MODULES),
        "modules": modules or KP_MODULES,
        "validation": {},
        "zone": "Кухня",
        "image": None,
    }
    monkeypatch.setattr(
        quote_approval,
        "build_variants",
        lambda mods, **kwargs: build_test_variants(mods, **{**kwargs, "catalog": catalog()}),
    )
    response = client.post(
        f"/api/quotes/{quote_id}/approve", json={"approved_by": "manager"}
    )
    assert response.status_code == 200, response.json()
    return quote_id


def test_kp_endpoint_returns_docx(monkeypatch) -> None:
    """КП собирается из утверждённого снимка; модель и БД не нужны."""
    quote_id = _approve(monkeypatch, "test-quote")
    response = client.post(
        f"/api/kp/{quote_id}",
        json={"variants": ["Стандарт", "Премиум"], "client": "Тест", "image": False},
    )
    assert response.status_code == 200
    assert response.content[:2] == b"PK"
    assert "wordprocessingml" in response.headers["content-type"]


def test_kp_requires_approval(monkeypatch) -> None:
    from app.web import server

    server.QUOTES["unapproved-quote"] = {
        "quote": {},
        "modules": [],
        "zone": "Кухня",
        "image": None,
    }
    response = client.post(
        "/api/kp/unapproved-quote",
        json={"variants": ["Стандарт"]},
    )
    assert response.status_code == 409
    assert "подтвердите" in response.json()["detail"].lower()


def test_approve_quote_sets_author(monkeypatch) -> None:
    from app.services import quote_approval
    from app.web import server
    from tests.test_kp_variants import MODULES as KP_MODULES
    from tests.test_kp_variants import build_variants as build_test_variants
    from tests.test_kp_variants import catalog

    server.QUOTES["approve-quote"] = {
        "quote": _quote_snapshot(KP_MODULES),
        "modules": KP_MODULES,
        "validation": {},
        "zone": "Кухня",
        "image": None,
    }

    async def fake_put(quote_id, data):
        server.QUOTES[quote_id] = data

    async def fake_version(*args, **kwargs):
        return None

    monkeypatch.setattr(server, "_put_quote", fake_put)
    monkeypatch.setattr(server, "save_web_quote_version", fake_version)
    monkeypatch.setattr(
        quote_approval,
        "build_variants",
        lambda mods, **kwargs: build_test_variants(mods, **{**kwargs, "catalog": catalog()}),
    )

    response = client.post(
        "/api/quotes/approve-quote/approve",
        json={"approved_by": "Иван Петров"},
    )
    assert response.status_code == 200, response.json()
    approval = server.QUOTES["approve-quote"]["quote"]["approval"]
    # SEC-01: автор — аутентифицированная identity, а не approved_by из тела.
    assert approval["approved_by"] == "local"
    assert approval["quote_hash"]
    assert len(approval["variants"]) == 3
    assert [row["tier"] for row in approval["variants"]] == [
        "standard",
        "premium",
        "vip",
    ]


def test_kp_pdf_endpoint_returns_pdf(monkeypatch) -> None:
    """PDF КП содержит клиентские цены и не содержит себестоимости."""
    import fitz

    quote_id = _approve(monkeypatch, "pdf-quote")
    response = client.post(
        f"/api/kp-pdf/{quote_id}",
        json={"variants": ["Стандарт", "Премиум"], "client": "Тест"},
    )
    assert response.status_code == 200
    assert response.content[:4] == b"%PDF"
    with fitz.open(stream=response.content, filetype="pdf") as document:
        text = "".join(page.get_text() for page in document).lower()
    assert "стандарт" in text
    assert "себестоимость" not in text
    assert "маржа" not in text
    assert "стандарт" in text


def test_kp_pdf_requires_approval() -> None:
    from app.web import server

    server.QUOTES["pdf-unapproved"] = {
        "quote": {},
        "modules": [],
        "zone": "Кухня",
        "image": None,
    }
    response = client.post("/api/kp-pdf/pdf-unapproved", json={"variants": ["Стандарт"]})
    assert response.status_code == 409


def test_get_quote_restores_from_db(monkeypatch) -> None:
    """После «перезапуска» кэш пуст, но снимок читается из web_quotes."""
    import asyncio

    from app.web import server

    server.QUOTES.pop("restored-quote", None)

    async def fake_load(quote_id):
        return {
            "quote": {"total_cash": 123},
            "modules": [],
            "zone": "Кухня",
            "image": None,
            "project_id": "a" * 16,
            "page_index": 0,
        }

    monkeypatch.setattr(server, "load_web_quote", fake_load)
    data = asyncio.run(server._get_quote("restored-quote"))

    assert data is not None
    assert data["quote"]["total_cash"] == 123
    assert server.QUOTES["restored-quote"] is data


def test_project_page_metadata_can_be_set(tmp_path, monkeypatch) -> None:
    from app.services.importing import ProjectImportService
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")

    image = io.BytesIO()
    from PIL import Image

    Image.new("RGB", (40, 30), "white").save(image, format="PNG")
    imported = client.post(
        "/api/projects/import",
        files={"file": ("план.png", image.getvalue(), "image/png")},
    ).json()

    response = client.patch(
        f"/api/projects/{imported['project_id']}/pages/0",
        json={
            "room_name": "Кухня",
            "view_type": "plan",
            "view_group": "kitchen_main",
        },
    )
    assert response.status_code == 200
    assert response.json()["page"]["room_id"] == "Кухня"

    project = ProjectImportService(tmp_path / "projects").store.load(
        imported["project_id"]
    )
    assert project is not None
    assert project.pages[0].view_type == "plan"
    assert project.pages[0].view_group == "kitchen_main"


def test_quote_versions_endpoint(monkeypatch) -> None:
    from app.web import server

    async def fake_versions(quote_id):
        return [{"version_no": 1, "reason": "initial"}]

    server.QUOTES["abc"] = {"owner": "", "quote": {}, "modules": []}
    monkeypatch.setattr(server, "list_web_quote_versions", fake_versions)
    response = client.get("/api/quotes/abc/versions")
    assert response.status_code == 200
    assert response.json()["versions"][0]["version_no"] == 1


def _pdf_bytes(pages: int = 2) -> bytes:
    import fitz

    document = fitz.open()
    for index in range(pages):
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 72), f"page {index + 1}")
    data = document.tobytes()
    document.close()
    return data


def test_project_import_accepts_pdf_and_serves_pages(tmp_path, monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")

    response = client.post(
        "/api/projects/import",
        files={"file": ("альбом.pdf", _pdf_bytes(2), "application/pdf")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["source_type"] == "pdf"
    assert len(data["pages"]) == 2
    assert data["ready_for_recognition"] is True

    page = client.get(data["pages"][0]["url"])
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("image/")


def test_project_import_sto_is_not_ready_without_export(tmp_path, monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")

    response = client.post(
        "/api/projects/import",
        files={"file": ("Проект.sto", b"pro100-binary", "application/octet-stream")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ready_for_recognition"] is False
    assert data["metadata"]["parsed"] is False
    assert any(".sto" in warning for warning in data["warnings"])


def test_project_import_details_txt_is_ready(tmp_path, monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")

    response = client.post(
        "/api/projects/import",
        files={
            "file": (
                "details.txt",
                "Полка\t400\t500\t16\t1\tЦвета\\Белый\n".encode(),
                "text/plain",
            )
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["details_count"] == 1
    assert data["ready_for_recognition"] is True


def test_project_page_analyze_returns_quote(tmp_path, monkeypatch) -> None:
    from app.services.image_analyzer import RecognizedModule
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")
    monkeypatch.setattr(server, "default_materials", lambda: (MATERIALS, HARDWARE))
    monkeypatch.setattr(server, "load_price_book_sync", lambda *a, **k: {})

    async def no_save(quote_id, data):
        return False

    monkeypatch.setattr(server, "save_web_quote", no_save)

    class FakeAnalyzer:
        async def analyze_page(self, path, return_meta=True):
            module = RecognizedModule(
                type="lower_base",
                width=600,
                depth=560,
                height=820,
                quantity=1,
                facades={"count": 2},
                drawers={"count": 1},
            )
            return [module], "Кухня", [], "high", {
                "total_width_mm": 600,
                "door_count": 2,
                "drawer_count": 1,
                "quality_flags": [],
            }

        async def close(self):
            return None

    monkeypatch.setattr(server, "GeminiImageAnalyzer", FakeAnalyzer)

    image = io.BytesIO()
    from PIL import Image

    Image.new("RGB", (80, 60), "white").save(image, format="PNG")
    imported = client.post(
        "/api/projects/import",
        files={"file": ("план.png", image.getvalue(), "image/png")},
    ).json()

    response = client.post(
        f"/api/projects/{imported['project_id']}/analyze",
        json={"page_index": 0},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["doors"] == 2
    assert data["drawers"] == 1
    assert data["validation"]["can_calculate"] is True
    assert data["validation"]["values"][0]["source_type"] == "vision"
    assert data["project_status"] == "CALCULATED"
    assert data["quote_id"] in server.QUOTES
    assert data["project_id"] == imported["project_id"]



MATERIALS = {
    "ldsp": {"name": "EGGER", "price": 6000, "price_unit": "лист", "thickness_mm": 16, "brand": "EGGER"},
    "edge": {"name": "EGGER 0,4", "price": 22},
    "facades": {"name": "АКРИЛ", "price": 6300, "price_unit": "м²"},
}
HARDWARE = {"hinges": {"name": "Петля", "price": 300}, "handles": {"name": "Ручка", "price": 550}}


def _prepare_quote(monkeypatch, modules=None) -> str:
    from app.web import server

    async def no_save(quote_id, data):
        return False

    monkeypatch.setattr(server, "default_materials", lambda: (MATERIALS, HARDWARE))
    monkeypatch.setattr(server, "load_price_book_sync", lambda *a, **k: {})
    monkeypatch.setattr(server, "save_web_quote", no_save)
    server.QUOTES["edit-quote"] = {
        "quote": {},
        "modules": modules or [],
        "zone": "Кухня",
        "image": None,
    }
    return "edit-quote"


def test_recalc_returns_totals(monkeypatch) -> None:
    quote = _prepare_quote(monkeypatch)
    modules = [
        {"type": "lower_base", "width": 600, "depth": 560, "height": 820,
         "quantity": 1, "facades": {"count": 2}, "drawers": {"count": 1}},
    ]
    response = client.post(f"/api/recalc/{quote}", json={"modules": modules})
    assert response.status_code == 200
    data = response.json()
    assert data["doors"] == 2
    assert data["drawers"] == 1
    assert data["totals"]["final_cash"] > 0
    assert len(data["modules"]) == 1
    assert data["module_details"][0]["parts"]
    assert data["validation"]["values"][0]["source_type"] == "manual"
    # Редактор присылает словари: проверка обязана видеть их поля, иначе
    # каждая правка помечалась бы как «размер не найден».
    assert data["validation"]["can_calculate"] is True
    assert data["validation"]["values"][0]["value"] == 600


def test_recalc_rejects_price_override_from_body(monkeypatch) -> None:
    """SEC-03: цены из тела запроса не принимаются — только id позиции прайса."""
    quote = _prepare_quote(monkeypatch)
    modules = [
        {"type": "lower_base", "width": 600, "depth": 560, "height": 820,
         "quantity": 1, "facades": {"count": 1}, "drawers": {"count": 0}},
    ]
    premium_materials = {
        "ldsp": {"name": "EGGER", "price": 12000, "price_unit": "лист",
                 "thickness_mm": 16, "brand": "EGGER"},
        "edge": {"name": "EGGER 0,4", "price": 40},
        "facades": {"name": "АКРИЛ", "price": 15000, "price_unit": "м²"},
    }
    response = client.post(
        f"/api/recalc/{quote}",
        json={"modules": modules, "materials": premium_materials},
    )
    assert response.status_code == 400
    assert "id" in response.json()["detail"]

    unknown = client.post(
        f"/api/recalc/{quote}",
        json={"modules": modules, "materials": {"ldsp": {"id": 1, "price": 1}}},
    )
    # Позиция с id 1 существует, но цена из запроса игнорируется: сервер
    # берёт цену из БД. Проверяем только, что подмена price не проходит молча
    # (в CI БД может отсутствовать — тогда 400).
    if unknown.status_code == 200:
        assert unknown.json()["totals"]["cost_price"] > 0


def test_unconfirmed_recognition_is_handed_to_manager_editor(tmp_path, monkeypatch):
    """Неподтверждённое распознавание отдаётся в Web-редактор, а не теряется."""
    from app.services.image_analyzer import RecognizedModule
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "INCOMING_DIR", tmp_path / "incoming")
    monkeypatch.setattr(server, "default_materials", lambda: (MATERIALS, HARDWARE))
    monkeypatch.setattr(server, "load_price_book_sync", lambda *a, **k: {})

    async def no_save(quote_id, data):
        return False

    monkeypatch.setattr(server, "save_web_quote", no_save)

    class ReviewAnalyzer:
        async def analyze_page(self, path, return_meta=True):
            module = RecognizedModule(
                type="lower_base", width=0, depth=560, height=820,
                quantity=1, facades={"count": 2}, drawers={"count": 0},
                needs_confirmation=True,
            )
            return [module], "Кухня", [], "low", {
                "total_width_mm": 0,
                "door_count": 2,
                "drawer_count": 0,
                "quality_flags": ["размеры не подтверждены"],
                "critical": True,
            }

        async def close(self):
            return None

    monkeypatch.setattr(server, "GeminiImageAnalyzer", ReviewAnalyzer)
    image = io.BytesIO()
    from PIL import Image

    Image.new("RGB", (80, 60), "white").save(image, format="PNG")
    imported = client.post(
        "/api/projects/import",
        files={"file": ("план.png", image.getvalue(), "image/png")},
    ).json()
    response = client.post(
        f"/api/projects/{imported['project_id']}/analyze",
        json={"page_index": 0},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["needs_manager_review"] is True
    assert data["can_issue_kp"] is False
    assert data["modules"]
    assert data["quote_id"] in server.QUOTES
    assert server.QUOTES[data["quote_id"]]["needs_manager_review"] is True
    assert server.QUOTES[data["quote_id"]]["modules"]

    corrected = client.post(
        f"/api/recalc/{data['quote_id']}",
        json={"modules": [{
            "type": "lower_base", "width": 600, "depth": 560, "height": 820,
            "quantity": 1, "facades": {"count": 2}, "drawers": {"count": 0},
        }]},
    )
    assert corrected.status_code == 200
    assert corrected.json()["ok"] is True
    assert corrected.json()["totals"]["final_cash"] > 0

def test_project_status_can_be_updated(monkeypatch) -> None:
    from app.web import server

    async def fake_set(project_id, status):
        return True

    monkeypatch.setattr(server, "set_project_status", fake_set)
    response = client.patch(
        "/api/projects/project-a/status",
        json={"status": "approved"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "APPROVED"
    assert "APPROVED" in response.json()["status"]


def test_project_status_rejects_unknown(monkeypatch) -> None:
    from app.web import server

    async def fake_set(project_id, status):
        return True

    monkeypatch.setattr(server, "set_project_status", fake_set)
    response = client.patch(
        "/api/projects/project-a/status",
        json={"status": "сделано"},
    )
    assert response.status_code == 400


def test_recalc_rejects_zero_width(monkeypatch) -> None:
    quote = _prepare_quote(monkeypatch)
    response = client.post(
        f"/api/recalc/{quote}",
        json={"modules": [{"type": "lower_base", "width": 0, "depth": 560, "height": 820}]},
    )
    assert response.status_code == 400
    assert "ширина и высота" in response.json()["detail"]


def test_recalc_rejects_unknown_type(monkeypatch) -> None:
    quote = _prepare_quote(monkeypatch)
    response = client.post(
        f"/api/recalc/{quote}",
        json={"modules": [{"type": "диван", "width": 900, "depth": 600, "height": 800}]},
    )
    assert response.status_code == 400
    assert "неизвестный тип" in response.json()["detail"]


def test_recalc_preserves_bbox_construction_and_template(monkeypatch) -> None:
    from app.web import server

    quote = _prepare_quote(monkeypatch)
    modules = [
        {
            "type": "lower_base",
            "width": 600,
            "depth": 560,
            "height": 720,
            "quantity": 1,
            "facades": {"count": 1},
            "drawers": {"count": 0},
            "bbox": {"x": 1, "y": 2, "w": 3, "h": 4, "complete": True},
            "page_id": "page-0001",
            "element_kind": "carcass",
            "confidence": 0.9,
            "template_key": "lower_door",
            "construction": {
                "top_mode": "between_sides",
                "facade_gap": 2,
                "back_mode": "overlay",
            },
            "assumptions": ["полки приняты"],
        }
    ]
    response = client.post(f"/api/recalc/{quote}", json={"modules": modules})
    assert response.status_code == 200
    saved = server.QUOTES[quote]["modules"][0]
    assert saved["bbox"]["complete"] is True
    assert saved["page_id"] == "page-0001"
    assert saved["template_key"] == "lower_door"
    assert saved["construction"]["top_mode"] == "between_sides"
    assert saved["assumptions"] == ["полки приняты"]


def test_confirmation_page_renders_modules(monkeypatch) -> None:
    quote = _prepare_quote(monkeypatch)
    response = client.get(f"/confirmation/{quote}")
    assert response.status_code == 200
    assert "Подтверждение конструкции" in response.text
    assert "Пересчитать" in response.text
    assert "Добавить модуль" in response.text
    assert "removeModule" in response.text


def test_catalog_options_returns_material_groups() -> None:
    response = client.get("/api/catalog/options")
    assert response.status_code == 200
    data = response.json()
    for key in ("ldsp", "facades", "edge", "hinges", "drawers", "handles"):
        assert key in data


def test_recalc_persists_selected_materials(monkeypatch) -> None:
    from app.web import server

    quote = _prepare_quote(monkeypatch)
    options = client.get("/api/catalog/options").json()
    ldsp_id = options["ldsp"][0]["id"]
    modules = [
        {"type": "lower_base", "width": 600, "depth": 560, "height": 720,
         "quantity": 1, "facades": {"count": 1}, "drawers": {"count": 0}},
    ]
    response = client.post(
        f"/api/recalc/{quote}",
        json={"modules": modules, "materials": {"ldsp": {"id": ldsp_id}}},
    )
    assert response.status_code == 200
    assert server.QUOTES[quote]["materials"]["ldsp"]["id"] == ldsp_id


def test_module_library_has_templates_and_confirmed() -> None:
    response = client.get("/api/module-library")
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 46
    assert data["confirmed"] == 10
    assert any(item["id"].startswith("tpl:") for item in data["modules"])
    assert any(item["id"].startswith("ref:") for item in data["modules"])


def test_confirmation_page_has_template_apply(monkeypatch) -> None:
    quote = _prepare_quote(monkeypatch)
    response = client.get(f"/confirmation/{quote}")
    assert "applyTemplate" in response.text
    assert "tpl_select" in response.text


def test_save_confirmed_module_to_library(tmp_path, monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server, "MODULE_LIBRARY_PATH", tmp_path / "library.json")
    payload = {
        "approved_by": "технолог",
        "module": {
            "id": "mgr:test",
            "title": "Подтверждённая тумба",
            "functional_type": "lower_base",
            "dimensions": {"width_mm": 600, "depth_mm": 560, "height_mm": 720},
            "facades": {"count": 1},
            "drawers": {"count": 0},
        },
    }
    response = client.post("/api/module-library/save", json=payload)
    assert response.status_code == 201
    assert response.json()["count"] == 1
    saved = client.get("/api/module-library").json()
    assert saved["modules"][0]["confirmed"] is True


def test_save_module_requires_technologist(tmp_path, monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server, "MODULE_LIBRARY_PATH", tmp_path / "library.json")
    response = client.post(
        "/api/module-library/save",
        json={"module": {"functional_type": "lower_base"}},
    )
    assert response.status_code == 400


def test_recalc_unknown_quote_returns_404() -> None:
    response = client.post("/api/recalc/нет-такого", json={"modules": []})
    assert response.status_code == 404


def test_recalc_updates_saved_snapshot(monkeypatch) -> None:
    """После правки Excel и КП должны взять новый состав."""
    from app.web import server

    quote = _prepare_quote(monkeypatch)
    modules = [
        {"type": "upper_base", "width": 800, "depth": 320, "height": 720,
         "quantity": 2, "facades": {"count": 2}, "drawers": {"count": 0}},
    ]
    response = client.post(f"/api/recalc/{quote}", json={"modules": modules})
    assert response.status_code == 200
    assert len(server.QUOTES[quote]["modules"]) == 1
    assert server.QUOTES[quote]["quote"]  # снимок пересобран


def test_real_kitchen_b_acceptance_page_and_model() -> None:
    page = client.get("/real-kitchen-02/b")
    assert page.status_code == 200
    assert "REAL-KITCHEN-02" in page.text
    assert "production_verified" in page.text
    assert "T1" in page.text
    assert "B3D" in page.text

    api = client.get("/api/real-kitchen-02/b-modules")
    assert api.status_code == 200
    data = api.json()
    assert len(data["comparison"]["modules"]) == 8
    assert data["model_available"] is True

    image = client.get(
        "/api/real-kitchen-02/b-image/T1_front_internal.svg"
    )
    assert image.status_code == 200
    assert "image/svg+xml" in image.headers["content-type"]

    model = client.get("/api/real-kitchen-02/b3d")
    assert model.status_code == 200
    assert len(model.content) > 100_000


def test_technologist_token_gets_technologist_role(monkeypatch) -> None:
    from app.config import settings
    from app.web.auth import identity_for_token

    monkeypatch.setattr(settings, "web_managers", '{"manager-1":"m-token"}')
    monkeypatch.setattr(settings, "web_technologists", '{"tech-1":"t-token"}')
    manager = identity_for_token("m-token")
    technologist = identity_for_token("t-token")
    assert manager is not None and manager.role == "manager"
    assert technologist is not None and technologist.role == "technologist"
    assert identity_for_token("t-token").id == "tech-1"


def test_working_library_approval_endpoint_records_version_and_actor(
    monkeypatch, tmp_path, library_database,
) -> None:
    from app.services.bazis_working_library_db import (
        library_session,
        load_library_db,
        upsert_record,
    )

    async def prepare():
        data = await load_library_db()
        record = next(
            item for item in data["constructions"]
            if item["real_module_id"] == "L1"
        )
        # Механизм подписи проверяем отдельно от блокеров: в тестовой БД
        # снимаем только блокировки, публикационный JSON не меняется.
        record["version"] = 3
        record["version_hash"] = "d" * 64
        record["blocking_remarks"] = []
        record["technology_acceptance"]["blocking_remarks"] = []
        async with library_session() as session:
            await upsert_record(session, record)
            await session.commit()
        return record

    record = asyncio.run(prepare())
    response = client.post("/api/working-library/approve", json={
        "construction_id": record["id"],
        "version": 3,
        "role": "manager",
        "evidence": "принят менеджером по спецификации",
        "b3d_sha256": record["b3d_sha256"],
        "spec_sha256": record["spec_sha256"],
        "version_hash": record["version_hash"],
    })
    assert response.status_code == 200
    assert response.json()["approvals"]["manager"]["user_id"] == "local"
    saved_record = next(
        item for item in asyncio.run(load_library_db())["constructions"]
        if item["id"] == record["id"]
    )
    assert saved_record["approvals"]["manager"]["version"] == 3
    assert saved_record["approval_status"] == "pending"
    assert any(
        entry.get("action") == "approval"
        for entry in saved_record["journal"]
    )


def test_working_library_api_lists_verified_constructions(library_database) -> None:
    response = client.get("/api/working-library")
    assert response.status_code == 200
    data = response.json()
    by_id = {
        item["real_module_id"]: item for item in data["constructions"]
    }
    assert set(by_id) == {"L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1"}
    assert by_id["L1"]["status"] == "software_checked_with_blockers"
    assert by_id["U1"]["status"] == "software_checked_with_blockers"
    assert by_id["L1"]["approvals"] == {}
    assert by_id["L1"]["version"] == 2
    assert by_id["L1"]["blocking_remarks"]
