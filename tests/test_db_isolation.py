"""TST-03: тесты не должны касаться рабочей data/furniture.db."""

from __future__ import annotations

from pathlib import Path

from app.config import settings
from app.services.order_store import db_path, load_order, save_order
from app.web import server


def test_database_url_points_to_temporary_copy() -> None:
    assert "furniture-calc-tests-" in settings.database_url
    assert "data/furniture.db" not in settings.database_url.replace("\\", "/")
    assert Path(db_path()).parent != Path("data")


def test_module_db_paths_point_to_temporary_copy() -> None:
    assert server.DB_PATH.name == "furniture.db"
    assert "furniture-calc-tests-" in str(server.DB_PATH)


def test_order_save_does_not_touch_production_database() -> None:
    production = Path("data/furniture.db")
    before = production.stat().st_mtime_ns if production.exists() else None

    save_order(
        "isolation-check",
        [{"id": "P1", "name": "Проверка изоляции"}],
        totals={"final_cash": 1},
        owner="tests",
    )
    loaded = load_order("isolation-check")
    assert loaded is not None
    assert loaded["owner"] == "tests"

    after = production.stat().st_mtime_ns if production.exists() else None
    assert after == before, "тест изменил рабочую data/furniture.db"
