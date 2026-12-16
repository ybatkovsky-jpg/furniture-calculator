"""Общие фикстуры тестов.

Главная задача этого файла — дать веб-тестам собственную изолированную базу
прайса. Раньше тесты читали `data/furniture.db`: локально файл есть, а в CI
его нет, и `price_items` не существует (sqlite создаёт пустой файл при
первом подключении). Теперь схема и несколько позиций создаются во
временном каталоге `tmp_path`, рабочая БД не затрагивается.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

# TST-03: тесты не должны писать в рабочую data/furniture.db. Изоляция
# выставляется ДО первого импорта app.*, иначе Settings и SQLAlchemy-движок
# захватят боевой DATABASE_URL. Копия делается через sqlite3.backup(), чтобы
# учесть WAL; в CI, где БД нет, создаётся пустая тестовая база.
_SESSION_DIR = Path(tempfile.mkdtemp(prefix="furniture-calc-tests-"))
_SESSION_DB = _SESSION_DIR / "furniture.db"
_SOURCE_DB = Path(__file__).resolve().parents[1] / "data" / "furniture.db"
if _SOURCE_DB.exists():
    _src = sqlite3.connect(_SOURCE_DB)
    _dst = sqlite3.connect(_SESSION_DB)
    try:
        _src.backup(_dst)
    finally:
        _dst.close()
        _src.close()

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_SESSION_DB.as_posix()}"
os.environ["PROJECTS_DIR"] = str(_SESSION_DIR / "projects")

# Копия рабочей БД может содержать заказы, созданные прошлыми прогонами
# тестов. Убираем их из копии, чтобы версии/утверждения не протекали между
# запусками (иначе test_approved_kp_is_frozen видит старое утверждение).
if _SESSION_DB.exists():
    _cleanup = sqlite3.connect(_SESSION_DB)
    try:
        for table in ("order_approvals", "order_versions"):
            try:
                _cleanup.execute(
                    f"delete from {table} "
                    "where order_id like 'itg-%' or order_id like 'iso-%'"
                )
            except sqlite3.OperationalError:
                pass
        try:
            _cleanup.execute(
                "delete from orders where id like 'itg-%' or id like 'iso-%'"
            )
        except sqlite3.OperationalError:
            pass
        _cleanup.commit()
    finally:
        _cleanup.close()

# Схема тестовой БД: в CI рабочей БД нет, а копия рабочей может отставать
# от моделей. Применяем Alembic к временной БД, а не create_all.
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]
_alembic = Config(str(_ROOT / "alembic.ini"))
_alembic.set_main_option("script_location", str(_ROOT / "alembic"))
command.upgrade(_alembic, "head")


@pytest.fixture(scope="session", autouse=True)
def _isolated_database_paths():
    """Все модульные DB_PATH указывают на копию, а не на рабочую базу."""
    from app.services import kp_variants, price_match_store
    from app.services import recognition_diagnostics
    from app.web import server

    monkeypatch = pytest.MonkeyPatch()
    for module in (server, kp_variants, price_match_store):
        monkeypatch.setattr(module, "DB_PATH", _SESSION_DB)
    monkeypatch.setattr(
        recognition_diagnostics,
        "TRACE_DIR",
        _SESSION_DIR / "recognition_diagnostics",
    )
    yield
    monkeypatch.undo()
    shutil.rmtree(_SESSION_DIR, ignore_errors=True)

# Схема повторяет реальную таблицу `price_items` в объёме, который читают
# веб-сервер, `price_book` и каталог вариантов КП.
_PRICE_SCHEMA = """
create table if not exists price_items (
    id integer primary key,
    name text not null,
    sku text,
    category text not null,
    subcategory text,
    brand text,
    unit_price real,
    price_unit text default 'шт',
    thickness_mm real,
    pack_size real,
    sheet_width_mm integer,
    sheet_height_mm integer,
    requires_manual_price integer default 0,
    description text,
    metadata_json text,
    is_active integer default 1,
    created_at text,
    updated_at text
)
"""

# Цены — из утверждённого прайса (снимок 2026-11-17/24), чтобы смета в
# тестах была правдоподобной, а не нулевой.
_SEED_ROWS: tuple[tuple, ...] = (
    # id, name, sku, category, brand, unit_price, price_unit, thickness,
    # sheet_w, sheet_h, is_active
    (1, "ЛДСП EGGER белый", "EGG-16-W", "ЛДСП", "EGGER", 6650, "лист", 16, 2750, 1830, 1),
    (2, "ЛДСП ТОМЛЕСДРЕВ", "TOM-16", "ЛДСП", "ТОМЛЕСДРЕВ", 3600, "лист", 16, 2800, 2070, 1),
    (3, "Кромка EGGER 0,4", "EDGE-04", "Кромка", "EGGER", 22, "м", 0.4, None, None, 1),
    (4, "Кромка EGGER 0,8", "EDGE-08", "Кромка", "EGGER", 41, "м", 0.8, None, None, 1),
    (5, "Кромка МДФ 1 мм", "EDGE-MDF-1", "Кромка", None, 41, "м", 1.0, None, None, 1),
    (6, "Фасад IVEGO ПВХ", "IVG-PVC", "Фасады", "IVEGO", 3900, "м²", None, None, None, 1),
    (7, "Петля EVO накладная", "EVO-H", "Петли", "EVO", 200, "шт", None, None, None, 1),
    (8, "Ящик СТАРТ", "START-D", "Ящики", "СТАРТ", 1656, "шт", None, None, None, 1),
    (9, "Ручка рейлинг", "H-RAIL", "Ручки", None, 550, "шт", None, None, None, 1),
    (10, "ХДФ 3 мм", "HDF-3", "ХДФ", None, 1380, "лист", 3, 2800, 2070, 1),
    (11, "Столешница 38 мм", "CT-38", "Столешницы", None, 12320, "м", None, None, None, 1),
    (12, "Конфирмат", "CONF", "Крепёж", None, 2, "шт", None, None, None, 1),
    (13, "Опора регулируемая", "FOOT", "Фурнитура", None, 50, "шт", None, None, None, 1),
    (14, "Цоколь", "PLINTH", "Плинтус", None, 1500, "шт", None, None, None, 1),
    (15, "Подвес", "WALL", "Крепёж", None, 120, "шт", None, None, None, 1),
    (16, "Ящик внутренний", "DRAWER-IN", "Ящики", None, 1200, "шт", None, None, None, 1),
    (17, "Неактивная позиция", "OLD", "ЛДСП", None, 100, "лист", 16, 2750, 1830, 0),
)


def create_price_database(path: Path) -> Path:
    """Создать SQLite-прайс с минимальным, но рабочим набором позиций."""
    connection = sqlite3.connect(path)
    try:
        connection.execute(_PRICE_SCHEMA)
        connection.executemany(
            "insert into price_items (id, name, sku, category, brand, unit_price, "
            "price_unit, thickness_mm, sheet_width_mm, sheet_height_mm, is_active) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            _SEED_ROWS,
        )
        connection.commit()
    finally:
        connection.close()
    return path


@pytest.fixture
def price_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Изолированный прайс для веб-тестов: рабочая БД не читается.

    Патчатся пути в веб-сервере и в каталоге вариантов КП, поэтому один и
    тот же временный файл видят все подсистемы.
    """
    from app.services import kp_variants
    from app.web import server

    database = create_price_database(tmp_path / "price_items.db")
    monkeypatch.setattr(server, "DB_PATH", database)
    monkeypatch.setattr(kp_variants, "DB_PATH", database)
    return database
