"""Заказы и версии КП в SQLAlchemy-хранилище.

STO-01…STO-04:
* история версий и владелец сохраняются, импорт JSON идемпотентен;
* конкурентная запись защищена повтором и опциональной проверкой версии;
* таблицы описаны моделями и Alembic, а не `CREATE TABLE` в `sqlite3`;
* `DATABASE_URL` — единственный источник: SQLite или PostgreSQL.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.urls import sync_database_url
from app.models import Base
from app.models.order import Order, OrderApproval, OrderVersion


class OrderConflictError(RuntimeError):
    """Заказ изменён другим пользователем: ожидаемая версия не совпала."""

    def __init__(self, order_id: str, expected: int, current: int) -> None:
        super().__init__(
            f"Заказ {order_id} изменён: ожидалась версия {expected}, "
            f"текущая {current}"
        )
        self.order_id = order_id
        self.expected = expected
        self.current = current


class OrderOwnershipError(RuntimeError):
    """Попытка записи в заказ другого владельца (внутри транзакции)."""


class MissingExpectedVersionError(RuntimeError):
    """Изменение существующего заказа без expected_version запрещено."""


_SCHEMA_LOCK = threading.Lock()
_PREPARED_SCHEMAS: set[str] = set()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def db_path(database_url: str | None = None) -> Path | None:
    """Путь SQLite-файла; для PostgreSQL — None (файла нет)."""
    url = database_url or settings.database_url
    if not str(url or "").startswith("sqlite"):
        return None
    raw = str(url).split("///", 1)[-1].split("?", 1)[0]
    return Path(raw)


def _build_engine(url: str) -> Engine:
    connect_args: dict[str, Any] = {}
    if url.startswith("sqlite"):
        connect_args = {"timeout": 10, "check_same_thread": False}
    engine = create_engine(url, future=True, connect_args=connect_args)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragma(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    return engine


@lru_cache(maxsize=8)
def _cached_engine(url: str) -> Engine:
    return _build_engine(url)


def _engine(database_path: Path | None = None) -> Engine:
    if database_path is not None:
        path = Path(database_path).resolve()
        url = f"sqlite:///{path.as_posix()}"
        engine = _cached_engine(url)
        # Явный временный путь (тесты/CLI) — схема создаётся моделями.
        # Рабочая БД обновляется только Alembic. create_all защищён
        # блокировкой: параллельные тесты не должны гоняться за DDL.
        key = str(path)
        with _SCHEMA_LOCK:
            if key not in _PREPARED_SCHEMAS:
                Base.metadata.create_all(engine)
                _PREPARED_SCHEMAS.add(key)
        return engine
    return _cached_engine(sync_database_url(settings.database_url))


def _loads(value: Any, default: Any) -> Any:
    """JSON из SQLAlchemy/старой TEXT-колонки без падения на мусоре."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return default
    return default


def _order_dict(order: Order, versions: list[OrderVersion]) -> dict[str, Any]:
    payload = _loads(order.settings, {}) or {}
    customer = _loads(order.customer, {}) or {}
    prop = _loads(order.property, {}) or {}
    rooms = _loads(order.rooms, []) or []
    return {
        "id": order.id,
        "products": _loads(order.products, []) or [],
        "customer": customer,
        "property": prop,
        "rooms": rooms,
        "totals": _loads(order.totals, {}) or {},
        "price_version": order.price_version,
        "policy_version": order.policy_version,
        "owner": order.owner or "local",
        "created_at": order.created_at,
        "updated_at": order.updated_at,
        "meta": {
            "payload": payload,
            "customer": customer,
            "property": prop,
            "rooms": rooms,
        },
        "versions": [_loads(row.snapshot, {}) or {} for row in versions],
    }


def save_order(
    order_id: str | None,
    products: list[dict[str, Any]],
    *,
    totals: dict[str, Any],
    price_version: str = "",
    policy_version: str = "1.0",
    reason: str = "save",
    meta: dict[str, Any] | None = None,
    owner: str = "local",
    database_path: Path | None = None,
    expected_version: int | None = None,
    require_owner: str | None = None,
) -> dict[str, Any]:
    """Сохранить заказ и новую версию.

    * `require_owner` проверяется **внутри** транзакции: нельзя перезаписать
      заказ другого менеджера даже при гонке (SEC-01);
    * для существующего заказа `expected_version` обязателен (STO-02);
    * при несовпадении версии выбрасывается `OrderConflictError`.
    """
    oid = order_id or uuid.uuid4().hex
    now = _now()
    meta = meta or {}
    engine = _engine(database_path)

    for attempt in range(6):
        try:
            with Session(engine) as session, session.begin():
                order = session.get(Order, oid)
                current = (
                    session.scalar(
                        select(func.max(OrderVersion.version_no)).where(
                            OrderVersion.order_id == oid
                        )
                    )
                    or 0
                )
                if order is not None:
                    if require_owner is not None and (order.owner or "local") != require_owner:
                        raise OrderOwnershipError("Нет доступа к заказу")
                    if expected_version is None:
                        raise MissingExpectedVersionError(
                            "Для изменения заказа нужен expected_version"
                        )
                    if current != expected_version:
                        raise OrderConflictError(oid, expected_version, current)
                if expected_version is not None and order is None and expected_version != 0:
                    raise OrderConflictError(oid, expected_version, 0)

                if order is None:
                    order = Order(
                        id=oid,
                        created_at=now,
                        updated_at=now,
                        owner=require_owner or owner or "local",
                    )
                    session.add(order)
                    session.flush()
                else:
                    # Не сбрасываем владельца, если вызывающий не передал его
                    # явно (историческое значение по умолчанию — "local").
                    if not (owner in ("", "local") and order.owner not in ("", "local")):
                        order.owner = owner or "local"
                    order.updated_at = now

                order.customer = _loads(meta.get("customer"), {})
                order.property = _loads(meta.get("property"), {})
                order.rooms = _loads(meta.get("rooms"), [])
                order.products = products or []
                order.settings = _loads(meta.get("payload"), {})
                order.totals = totals or {}
                order.price_version = price_version
                order.policy_version = policy_version

                version_no = current + 1
                snapshot = {
                    "version": version_no,
                    "created_at": now,
                    "reason": reason,
                    "products": (totals or {}).get("products") or products,
                    "totals": totals,
                    "price_version": price_version,
                    "policy_version": policy_version,
                    "meta": meta,
                }
                session.add(
                    OrderVersion(
                        order_id=oid,
                        version_no=version_no,
                        snapshot=snapshot,
                        reason=reason,
                        created_at=now,
                    )
                )
            return load_order(oid, database_path=database_path) or {}
        except (IntegrityError, OperationalError):
            if attempt == 5:
                raise
            time.sleep(0.01 * (attempt + 1))
            continue
    raise RuntimeError("Не удалось сохранить заказ")


def load_order(
    order_id: str, *, database_path: Path | None = None
) -> dict[str, Any] | None:
    engine = _engine(database_path)
    with Session(engine) as session:
        order = session.get(Order, order_id)
        if order is None:
            return None
        versions = list(
            session.scalars(
                select(OrderVersion)
                .where(OrderVersion.order_id == order_id)
                .order_by(OrderVersion.version_no)
            )
        )
        return _order_dict(order, versions)


def list_versions(
    order_id: str, *, database_path: Path | None = None
) -> list[dict[str, Any]]:
    order = load_order(order_id, database_path=database_path)
    return list(order.get("versions", [])) if order else []


def load_version(
    order_id: str, version_no: int, *, database_path: Path | None = None
) -> dict[str, Any] | None:
    """Конкретный сохранённый снимок версии (STO-01/CORE-03)."""
    engine = _engine(database_path)
    with Session(engine) as session:
        row = session.scalar(
            select(OrderVersion).where(
                OrderVersion.order_id == order_id,
                OrderVersion.version_no == int(version_no),
            )
        )
        return _loads(row.snapshot, {}) if row else None


def migrate_json(
    path: Path = Path("data/orders.json"),
    *,
    database_path: Path | None = None,
) -> int:
    """Идемпотентно перенести JSON в БД, сохранив версии и владельца.

    Исходный файл не переименовывается и не удаляется: повторный запуск
    добавляет только недостающие версии (STO-01).
    """
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    engine = _engine(database_path)
    imported = 0
    for oid, payload in (data.get("orders") or {}).items():
        versions = list(payload.get("versions") or [])
        created = (
            str(versions[0].get("created_at"))
            if versions and versions[0].get("created_at")
            else _now()
        )
        updated = (
            str(versions[-1].get("created_at"))
            if versions and versions[-1].get("created_at")
            else created
        )
        owner = str(payload.get("owner") or "local")
        meta = payload.get("meta") or {}
        with Session(engine) as session, session.begin():
            order = session.get(Order, oid)
            if order is None:
                order = Order(
                    id=oid,
                    customer=_loads(meta.get("customer"), {}),
                    property=_loads(meta.get("property"), {}),
                    rooms=_loads(meta.get("rooms"), []),
                    products=payload.get("products") or [],
                    settings=_loads(meta.get("payload"), {}),
                    totals=payload.get("totals") or {},
                    price_version=payload.get("price_version") or "",
                    policy_version=payload.get("policy_version") or "1.0",
                    owner=owner,
                    created_at=created,
                    updated_at=updated,
                )
                session.add(order)
                imported += 1
            existing_versions = {
                int(row)
                for row in session.scalars(
                    select(OrderVersion.version_no).where(
                        OrderVersion.order_id == oid
                    )
                )
            }
            if not versions:
                versions = [
                    {
                        "version": 1,
                        "created_at": created,
                        "reason": "json-import",
                        "products": payload.get("products") or [],
                        "totals": payload.get("totals") or {},
                        "price_version": payload.get("price_version") or "",
                        "policy_version": payload.get("policy_version") or "1.0",
                    }
                ]
            for index, version in enumerate(versions, start=1):
                number = int(version.get("version") or index)
                if number in existing_versions:
                    continue
                session.add(
                    OrderVersion(
                        order_id=oid,
                        version_no=number,
                        snapshot=version,
                        reason=str(version.get("reason") or "json-import"),
                        created_at=str(version.get("created_at") or created),
                    )
                )
            for approval in payload.get("approvals") or []:
                number = int(approval.get("version_no") or approval.get("version") or 0)
                if not number:
                    continue
                exists = session.scalar(
                    select(OrderApproval.id).where(
                        OrderApproval.order_id == oid,
                        OrderApproval.version_no == number,
                    )
                )
                if exists:
                    continue
                approval_snapshot = approval.get("snapshot") or approval
                if isinstance(approval_snapshot, dict) and "approved_by" not in approval_snapshot:
                    approval_snapshot = {
                        **approval_snapshot,
                        "approved_by": approval.get("approved_by"),
                    }
                session.add(
                    OrderApproval(
                        order_id=oid,
                        version_no=number,
                        snapshot=approval_snapshot,
                        approved_by=str(approval.get("approved_by") or ""),
                        created_at=str(approval.get("created_at") or updated),
                    )
                )
    return imported


def list_orders(
    owner: str | None = "local", *, database_path: Path | None = None
) -> list[dict[str, Any]]:
    engine = _engine(database_path)
    with Session(engine) as session:
        statement = select(Order)
        if owner is not None:
            statement = statement.where(func.coalesce(Order.owner, "local") == owner)
        statement = statement.order_by(Order.updated_at.desc())
        return [
            {
                "id": order.id,
                "products": len(_loads(order.products, []) or []),
                "updated_at": order.updated_at,
                "price_version": order.price_version,
                "policy_version": order.policy_version,
            }
            for order in session.scalars(statement)
        ]


def approve_order(
    order_id: str,
    version_no: int,
    snapshot: dict[str, Any],
    approved_by: str = "manager",
    *,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Зафиксировать утверждённый КП; повторная версия не перезаписывается."""
    engine = _engine(database_path)
    try:
        with Session(engine) as session, session.begin():
            existing = session.scalar(
                select(OrderApproval).where(
                    OrderApproval.order_id == order_id,
                    OrderApproval.version_no == version_no,
                )
            )
            if existing is not None:
                return _loads(existing.snapshot, {}) or {}
            session.add(
                OrderApproval(
                    order_id=order_id,
                    version_no=version_no,
                    snapshot=snapshot,
                    approved_by=approved_by,
                    created_at=_now(),
                )
            )
    except IntegrityError:
        # Параллельное утверждение той же версии — возвращаем существующее.
        return get_approval(order_id, database_path=database_path) or {}
    return get_approval(order_id, database_path=database_path) or {}


def get_approval(
    order_id: str, *, database_path: Path | None = None
) -> dict[str, Any] | None:
    engine = _engine(database_path)
    with Session(engine) as session:
        approval = session.scalar(
            select(OrderApproval)
            .where(OrderApproval.order_id == order_id)
            .order_by(OrderApproval.version_no.desc())
            .limit(1)
        )
        return _loads(approval.snapshot, {}) if approval else None


def backup_database(
    target: Path | None = None, *, database_path: Path | None = None
) -> Path | None:
    """Согласованная резервная копия SQLite; для PostgreSQL — None."""
    source = database_path or db_path()
    if source is None or not Path(source).exists():
        return None
    source = Path(source)
    target = target or Path("data/backups") / f"furniture-{datetime.now(UTC):%Y%m%d-%H%M%S}.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(source, timeout=10)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target
