"""FIN-08 fail-closed: недоступность БД не подменяет политику config."""

from __future__ import annotations

import pytest

from app.config import settings
from app.services.pricing_policy import PolicyUnavailableError, load_default_policy_sync
from app.web import server


def test_policy_loader_raises_when_db_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(
        settings,
        "database_url",
        "sqlite+aiosqlite:///Z:/definitely_missing_dir_12345/furniture.db",
    )
    with pytest.raises(PolicyUnavailableError, match="недоступна"):
        load_default_policy_sync()


def test_web_order_does_not_fallback_to_config(monkeypatch) -> None:
    def broken():
        raise PolicyUnavailableError("Финансовая политика недоступна")

    monkeypatch.setattr(server, "load_default_policy_sync", broken)
    with pytest.raises(PolicyUnavailableError):
        server._calculate_web_order(
            {
                "products": [
                    {"id": "P1", "name": "Тумба", "material": 1000, "edge": 0,
                     "facade": 0, "hardware": 0},
                ]
            }
        )
