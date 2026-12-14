"""STO-01/STO-02: полная история заказов и конкурентная запись."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

import app.services.order_store as store
from app.services.order_store import OrderConflictError


def _order_payload(owner: str = "manager-A") -> dict:
    return {
        "products": [{"id": "P1", "name": "Тумба", "material": 1000}],
        "totals": {"final_cash": 100},
        "price_version": "price-1",
        "policy_version": "0.9",
        "owner": owner,
        "meta": {
            "payload": {"products": [{"id": "P1", "name": "Тумба"}]},
            "customer": {"id": "C1", "name": "Клиент"},
            "property": {"id": "P1"},
            "rooms": [{"id": "R1", "name": "Кухня"}],
        },
        "versions": [
            {
                "version": 1,
                "created_at": "2026-12-01T10:00:00+00:00",
                "reason": "initial",
                "products": [{"id": "P1", "name": "Тумба"}],
                "totals": {"final_cash": 100},
                "price_version": "price-1",
                "policy_version": "0.9",
            },
            {
                "version": 2,
                "created_at": "2026-12-02T10:00:00+00:00",
                "reason": "discount",
                "products": [{"id": "P1", "name": "Тумба"}],
                "totals": {"final_cash": 90},
                "price_version": "price-1",
                "policy_version": "0.9",
            },
            {
                "version": 3,
                "created_at": "2026-12-03T10:00:00+00:00",
                "reason": "approved",
                "products": [{"id": "P1", "name": "Тумба"}],
                "totals": {"final_cash": 90},
                "price_version": "price-1",
                "policy_version": "0.9",
            },
        ],
        "approvals": [
            {
                "version_no": 3,
                "approved_by": "manager-A",
                "created_at": "2026-12-03T11:00:00+00:00",
                "snapshot": {"version_no": 3, "kp": "КП"},
            }
        ],
    }


def test_json_import_preserves_versions_owner_and_source(tmp_path: Path) -> None:
    source = tmp_path / "orders.json"
    payload = {"orders": {"old-1": _order_payload()}}
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    db = tmp_path / "orders.db"

    assert store.migrate_json(source, database_path=db) == 1
    order = store.load_order("old-1", database_path=db)
    assert order is not None
    assert order["owner"] == "manager-A"
    assert [row["version"] for row in order["versions"]] == [1, 2, 3]
    assert order["versions"][1]["reason"] == "discount"
    assert source.exists(), "исходный JSON не должен переименовываться"
    assert store.get_approval("old-1", database_path=db)["approved_by"] == "manager-A"

    # Повторный импорт не создаёт дублей версий.
    assert store.migrate_json(source, database_path=db) == 0
    assert len(store.load_order("old-1", database_path=db)["versions"]) == 3


def test_owner_is_preserved_on_default_save(tmp_path: Path) -> None:
    db = tmp_path / "orders.db"
    store.save_order("o-1", [{"id": "P1"}], totals={"final_cash": 1}, owner="alice",
                     database_path=db)
    store.save_order("o-1", [{"id": "P2"}], totals={"final_cash": 2},
                     expected_version=1, database_path=db)
    order = store.load_order("o-1", database_path=db)
    assert order is not None
    assert order["owner"] == "alice"
    assert len(order["versions"]) == 2


def test_missing_expected_version_rejected(tmp_path: Path) -> None:
    """STO-02: изменение существующего заказа без expected_version запрещено."""
    db = tmp_path / "orders.db"
    store.save_order("o-1", [{"id": "P1"}], totals={"final_cash": 1},
                     database_path=db)
    with pytest.raises(store.MissingExpectedVersionError):
        store.save_order("o-1", [{"id": "P2"}], totals={"final_cash": 2},
                         database_path=db)


def test_expected_version_conflict(tmp_path: Path) -> None:
    db = tmp_path / "orders.db"
    store.save_order("o-1", [{"id": "P1"}], totals={"final_cash": 1},
                     database_path=db)
    with pytest.raises(OrderConflictError) as exc:
        store.save_order("o-1", [{"id": "P2"}], totals={"final_cash": 2},
                         expected_version=0, database_path=db)
    assert exc.value.current == 1
    # Корректная ожидаемая версия проходит.
    store.save_order("o-1", [{"id": "P3"}], totals={"final_cash": 3},
                     expected_version=1, database_path=db)
    assert len(store.load_order("o-1", database_path=db)["versions"]) == 2


def test_concurrent_create_only_one_owner_wins(tmp_path: Path) -> None:
    """SEC-01: два менеджера не могут одновременно создать/перезаписать заказ."""
    db = tmp_path / "orders.db"
    successes: list[str] = []
    errors: list[str] = []

    def worker(index: int) -> None:
        try:
            store.save_order(
                "same", [{"id": f"P{index}"}],
                totals={"final_cash": index}, owner=f"u{index}",
                require_owner=f"u{index}", database_path=db,
            )
            successes.append(f"u{index}")
        except Exception as exc:  # noqa: BLE001
            errors.append(type(exc).__name__)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(successes) == 1, (successes, errors)
    order = store.load_order("same", database_path=db)
    assert order is not None
    assert len(order["versions"]) == 1
    assert order["owner"] == successes[0]
    assert all(error in {"OrderOwnershipError", "OrderConflictError"} for error in errors)


def test_postgres_url_has_no_sqlite_fallback() -> None:
    assert store.db_path("postgresql+psycopg://user:pass@localhost/db") is None


def test_order_store_uses_sync_driver_for_postgres(monkeypatch) -> None:
    from app.config import settings

    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+asyncpg://user:pass@localhost:5432/furniture",
    )
    engine = store._engine()
    assert engine.url.drivername == "postgresql+psycopg"
    assert store.db_path() is None
    assert store.backup_database() is None
