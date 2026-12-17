"""Защитные механизмы веб-слоя: лимиты, кэш, маскировка, восстановление БД."""

from __future__ import annotations

import asyncio
import io

import pytest
from fastapi.testclient import TestClient

from app.config import mask_database_url
from app.web.server import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, price_database):
    from app.web import server

    async def no_save(quote_id, data):
        return False

    monkeypatch.setattr(server, "save_web_quote", no_save)
    server._RECENT_RECOGNITIONS.clear()
    yield
    server._RECENT_RECOGNITIONS.clear()


def test_recognition_rate_limit(monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server.settings, "web_recognition_rate_limit", 1)
    first = client.post(
        "/api/analyze",
        files={"file": ("note.txt", io.BytesIO(b"x"), "text/plain")},
    )
    second = client.post(
        "/api/analyze",
        files={"file": ("note.txt", io.BytesIO(b"x"), "text/plain")},
    )

    assert first.status_code == 400  # формат отклонён, но попытка учтена
    assert second.status_code == 429
    assert "распознаваний" in second.json()["detail"]


def test_quote_cache_is_bounded(monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server.settings, "web_quotes_cache_limit", 2)
    server.QUOTES.clear()
    for index in range(3):
        asyncio.run(server._put_quote(f"q{index}", {"quote": {}, "modules": []}))

    assert len(server.QUOTES) == 2
    assert "q0" not in server.QUOTES


def test_mask_database_url_never_leaks_password() -> None:
    masked = mask_database_url("postgresql://user:secret@host/db")
    assert "secret" not in masked

    # Неразбираемый URL не должен возвращаться как есть: в нём может быть пароль.
    broken = mask_database_url("это не url с паролем secret")
    assert "secret" not in broken


def test_upload_rejects_oversized_pdf(monkeypatch) -> None:
    from app.web import server

    monkeypatch.setattr(server.settings, "import_max_pdf_mb", 1)
    response = client.post(
        "/api/projects/import",
        files={
            "file": (
                "album.pdf",
                io.BytesIO(b"%PDF-1.4" + b"0" * (1024 * 1024 + 16)),
                "application/pdf",
            )
        },
    )
    assert response.status_code == 413


def test_upload_accepts_pro100_sto_larger_than_twenty_mb(
    monkeypatch, tmp_path
) -> None:
    from app.web import server

    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server.settings, "import_max_image_mb", 1)
    monkeypatch.setattr(server.settings, "import_max_pro100_mb", 30)
    payload = b"x" * (21 * 1024 * 1024)
    response = client.post(
        "/api/projects/import",
        files={
            "file": (
                "Большой проект.sto",
                io.BytesIO(payload),
                "application/octet-stream",
            )
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ok"] is True
    assert data["source_type"] == "pro100"
