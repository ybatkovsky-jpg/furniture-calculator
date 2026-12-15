"""SQLAlchemy/Alembic-хранилище рабочей библиотеки.

Версии конструкций, подтверждения и журнал живут в отдельной БД
``data/working_library.db`` (можно переопределить
``WORKING_LIBRARY_DATABASE_URL``). Рабочая БД прайсов/расчётов не
изменяется; JSON-библиотека остаётся экспортируемым артефактом и seed-ом.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.db.urls import sync_database_url
from app.models.working_library import (
    WorkingLibraryApproval,
    WorkingLibraryConstruction,
    WorkingLibraryJournal,
    WorkingLibraryVersion,
)

ROOT = Path(__file__).resolve().parents[2]
LIBRARY_JSON = ROOT / "docs" / "bazis" / "working_library" / "library.json"
_APPROVAL_LOCKS: dict[str, asyncio.Lock] = {}


def library_database_url() -> str:
    explicit = (settings.working_library_database_url or "").strip()
    if explicit:
        return explicit
    target = ROOT / "data" / "working_library.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{target.as_posix()}"


def _ensure_parent(url: str) -> None:
    if not url.startswith("sqlite"):
        return
    from sqlalchemy.engine import make_url

    database = make_url(url).database
    if not database or database == ":memory:":
        return
    path = Path(database)
    if not path.is_absolute():
        path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)


def init_library_db(url: str | None = None) -> None:
    """Применить Alembic-миграции к отдельной БД библиотеки."""
    from alembic.config import Config

    from alembic import command

    target = url or library_database_url()
    _ensure_parent(target)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.attributes["database_url"] = sync_database_url(target)
    command.upgrade(cfg, "head")


@asynccontextmanager
async def library_session(url: str | None = None):
    target = url or library_database_url()
    _ensure_parent(target)
    engine = create_async_engine(target, future=True)
    if target.startswith("sqlite"):
        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA busy_timeout=10000")
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


def _journal_row(entry: dict, construction_id: str | None, version: int | None):
    return WorkingLibraryJournal(
        construction_id=entry.get("construction_id") or construction_id,
        version_no=entry.get("version") or version,
        action=str(entry.get("action") or "unknown"),
        actor=entry.get("actor"),
        details=entry.get("details"),
        created_at=entry.get("at") or entry.get("created_at"),
    )


async def upsert_record(session, record: dict) -> tuple[WorkingLibraryConstruction, WorkingLibraryVersion]:
    """Создать версию; уже существующая версия не перезаписывается."""
    construction_id = str(record["id"])
    version_no = int(record.get("version") or 1)
    construction = await session.get(WorkingLibraryConstruction, construction_id)
    now = datetime.now(UTC).isoformat()
    if construction is None:
        construction = WorkingLibraryConstruction(
            id=construction_id,
            real_module_id=str(record["real_module_id"]),
            title=str(record.get("title") or construction_id),
            functional_type=record.get("functional_type"),
            dimensions=record.get("dimensions_mm") or {},
            source_construction=record.get("source_construction"),
            created_at=now, updated_at=now,
        )
        session.add(construction)
        await session.flush()
    version = (
        await session.execute(
            select(WorkingLibraryVersion).where(
                WorkingLibraryVersion.construction_id == construction_id,
                WorkingLibraryVersion.version_no == version_no,
            )
        )
    ).scalar_one_or_none()
    if version is not None:
        immutable_fields = {
            "b3d_file": str(record["b3d_file"]),
            "b3d_sha256": str(record["b3d_sha256"]),
            "spec_sha256": str(record["spec_sha256"]),
            "version_hash": str(record["version_hash"]),
        }
        changed = [
            field for field, value in immutable_fields.items()
            if str(getattr(version, field)) != value
        ]
        existing_record = version.record or {}
        comparable_existing = {
            key: value for key, value in existing_record.items()
            if key != "journal"
        }
        comparable_new = {
            key: value for key, value in record.items()
            if key != "journal"
        }
        if not changed and comparable_existing == comparable_new:
            return construction, version
        raise ValueError(
            "версия неизменяема: создайте следующую версию с новыми хешами"
        )
    construction.title = str(record.get("title") or construction.title)
    construction.functional_type = record.get("functional_type")
    construction.dimensions = record.get("dimensions_mm") or {}
    construction.source_construction = record.get("source_construction")
    construction.updated_at = now
    if version is None:
        version = WorkingLibraryVersion(
            construction_id=construction_id,
            version_no=version_no,
            b3d_file=str(record["b3d_file"]),
            b3d_sha256=str(record["b3d_sha256"]),
            spec_sha256=str(record["spec_sha256"]),
            version_hash=str(record["version_hash"]),
            status=str(record.get("status") or "draft"),
            approval_status=str(record.get("approval_status") or "pending"),
            complete=bool(record.get("complete")),
            record=record,
            created_at=record.get("created_at") or now,
        )
        session.add(version)
        await session.flush()
    for entry in record.get("journal") or []:
        session.add(_journal_row(entry, construction_id, version_no))
    return construction, version


async def seed_library_db(
    library_path: Path | None = None,
    *,
    url: str | None = None,
) -> int:
    """Загрузить JSON-экспорт в SQLAlchemy-хранилище (идемпотентно)."""
    path = library_path or LIBRARY_JSON
    library = json.loads(path.read_text(encoding="utf-8"))
    init_library_db(url)
    count = 0
    async with library_session(url) as session:
        for record in library.get("constructions") or []:
            await upsert_record(session, record)
            count += 1
        await session.commit()
    return count


async def ensure_library_db() -> None:
    """Инициализировать отдельную БД библиотеки и засеять её при первом старте."""
    await asyncio.to_thread(init_library_db)
    current = await load_library_db()
    if not current.get("constructions"):
        await seed_library_db()


async def load_library_db(
    *,
    url: str | None = None,
    include_journal: bool = True,
) -> dict:
    """Собрать библиотеку из БД: последние версии и подтверждения."""
    async with library_session(url) as session:
        constructions = (
            await session.execute(
                select(WorkingLibraryConstruction).order_by(
                    WorkingLibraryConstruction.id
                )
            )
        ).scalars().all()
        result = []
        for construction in constructions:
            version = (
                await session.execute(
                    select(WorkingLibraryVersion)
                    .where(
                        WorkingLibraryVersion.construction_id == construction.id
                    )
                    .order_by(WorkingLibraryVersion.version_no.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if version is None:
                continue
            record = deepcopy(version.record or {})
            record.update({
                "id": construction.id,
                "real_module_id": construction.real_module_id,
                "title": construction.title,
                "functional_type": construction.functional_type,
                "dimensions_mm": construction.dimensions,
                "version": version.version_no,
                "b3d_file": version.b3d_file,
                "b3d_sha256": version.b3d_sha256,
                "spec_sha256": version.spec_sha256,
                "version_hash": version.version_hash,
                "status": version.status,
                "approval_status": version.approval_status,
                "complete": version.complete,
            })
            approvals = (
                await session.execute(
                    select(WorkingLibraryApproval).where(
                        WorkingLibraryApproval.version_id == version.id
                    )
                )
            ).scalars().all()
            record["approvals"] = {
                row.role: {
                    "user_id": row.user_id,
                    "role": row.role,
                    "version": row.version_no,
                    "b3d_sha256": row.b3d_sha256,
                    "spec_sha256": row.spec_sha256,
                    "version_hash": row.version_hash,
                    "evidence": row.evidence,
                    "at": row.created_at,
                }
                for row in approvals
            }
            complete = {"manager", "technologist"} <= {
                row.role for row in approvals
            }
            record["approval_status"] = "approved" if complete else "pending"
            if complete:
                record["status"] = "approved"
            journal = (
                await session.execute(
                    select(WorkingLibraryJournal)
                    .where(
                        WorkingLibraryJournal.construction_id == construction.id
                    )
                    .order_by(WorkingLibraryJournal.id)
                )
            ).scalars().all()
            record["journal"] = [
                {
                    "action": row.action,
                    "construction_id": row.construction_id,
                    "version": row.version_no,
                    "actor": row.actor,
                    "details": row.details,
                    "at": row.created_at,
                }
                for row in journal
            ]
            result.append(record)
        journal_rows = []
        if include_journal:
            journal_rows = (
                await session.execute(
                    select(WorkingLibraryJournal).order_by(
                        WorkingLibraryJournal.id
                    )
                )
            ).scalars().all()
        return {
            "schema_version": 1,
            "constructions": result,
            "journal": [
                {
                    "action": row.action,
                    "construction_id": row.construction_id,
                    "version": row.version_no,
                    "actor": row.actor,
                    "details": row.details,
                    "at": row.created_at,
                }
                for row in journal_rows
            ],
        }


async def _approve_library_version(
    construction_id: str,
    *,
    version: int,
    role: str,
    identity: dict,
    evidence: str,
    b3d_sha256: str,
    spec_sha256: str,
    expected_version_hash: str,
    url: str | None = None,
) -> dict:
    """Подтвердить версию в БД; блокеры и хеши проверяются до записи."""
    if role not in {"manager", "technologist"}:
        raise ValueError("роль должна быть manager или technologist")
    if not identity.get("authorized") or not identity.get("id"):
        raise PermissionError("нужна авторизованная личность")
    if identity.get("role") != role:
        raise PermissionError("роль пользователя не совпадает с ролью подтверждения")
    if not evidence:
        raise ValueError("нужно evidence")
    async with library_session(url) as session:
        version_row = (
            await session.execute(
                select(WorkingLibraryVersion).where(
                    WorkingLibraryVersion.construction_id == construction_id,
                    WorkingLibraryVersion.version_no == int(version),
                )
            )
        ).scalar_one_or_none()
        if version_row is None:
            raise KeyError(construction_id)
        if version_row.b3d_sha256 != b3d_sha256:
            raise ValueError("B3D не совпадает с принятой версией")
        if version_row.spec_sha256 != spec_sha256:
            raise ValueError("спецификация не совпадает с принятой версией")
        if not expected_version_hash or version_row.version_hash != expected_version_hash:
            raise ValueError("хеш версии не совпадает с ожидаемым")
        record = deepcopy(version_row.record or {})
        if record.get("blocking_remarks"):
            raise ValueError("есть блокирующие технологические замечания")
        existing = (
            await session.execute(
                select(WorkingLibraryApproval).where(
                    WorkingLibraryApproval.version_id == version_row.id,
                    WorkingLibraryApproval.role == role,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ValueError("эта роль уже подтвердила версию")
        now = identity.get("at") or datetime.now(UTC).isoformat()
        session.add(WorkingLibraryApproval(
            version_id=version_row.id,
            construction_id=construction_id,
            version_no=version_row.version_no,
            role=role,
            user_id=str(identity["id"]),
            evidence=evidence,
            b3d_sha256=b3d_sha256,
            spec_sha256=spec_sha256,
            version_hash=version_row.version_hash,
            created_at=now,
        ))
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise ValueError("эта роль уже подтвердила версию") from exc
        approval_rows = (
            await session.execute(
                select(WorkingLibraryApproval).where(
                    WorkingLibraryApproval.version_id == version_row.id
                )
            )
        ).scalars().all()
        approvals = {
            row.role: {
                "user_id": row.user_id,
                "role": row.role,
                "version": row.version_no,
                "b3d_sha256": row.b3d_sha256,
                "spec_sha256": row.spec_sha256,
                "version_hash": row.version_hash,
                "evidence": row.evidence,
                "at": row.created_at,
            }
            for row in approval_rows
        }
        complete = {"manager", "technologist"} <= set(approvals)
        version_row.approval_status = "approved" if complete else "pending"
        if complete:
            version_row.status = "approved"
        record["approvals"] = approvals
        record["approval_status"] = version_row.approval_status
        if complete:
            record["status"] = version_row.status
        # Сам снимок версии (record) не мутируем: подтверждения хранятся
        # отдельными строками, а version_hash фиксирует принятый снимок.
        approval_entry = approvals[role]
        approval_entry.update({
            "user_id": str(identity["id"]),
            "role": role,
            "version": version_row.version_no,
            "b3d_sha256": b3d_sha256,
            "spec_sha256": spec_sha256,
            "version_hash": version_row.version_hash,
            "evidence": evidence,
            "at": now,
        })
        session.add(WorkingLibraryJournal(
            construction_id=construction_id,
            version_no=version_row.version_no,
            action="approval",
            actor={
                "id": str(identity["id"]),
                "role": role,
                "authorized": True,
            },
            details={
                "role": role,
                "evidence": evidence,
                "b3d_sha256": b3d_sha256,
                "spec_sha256": spec_sha256,
                "version_hash": version_row.version_hash,
            },
            created_at=now,
        ))
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ValueError("эта роль уже подтвердила версию") from exc
        return record


async def approve_library_version(
    construction_id: str,
    *,
    version: int,
    role: str,
    identity: dict,
    evidence: str,
    b3d_sha256: str,
    spec_sha256: str,
    expected_version_hash: str,
    url: str | None = None,
) -> dict:
    """Подтвердить версию; одновременные роли сериализуются и не теряются."""
    lock_key = url or library_database_url()
    lock = _APPROVAL_LOCKS.setdefault(lock_key, asyncio.Lock())
    async with lock:
        return await _approve_library_version(
            construction_id,
            version=version,
            role=role,
            identity=identity,
            evidence=evidence,
            b3d_sha256=b3d_sha256,
            spec_sha256=spec_sha256,
            expected_version_hash=expected_version_hash,
            url=url,
        )


async def delete_all_library_rows(url: str | None = None) -> None:
    """Только для тестовой БД: очистить таблицы библиотеки."""
    async with library_session(url) as session:
        for model in (
            WorkingLibraryApproval, WorkingLibraryVersion,
            WorkingLibraryJournal, WorkingLibraryConstruction,
        ):
            await session.execute(delete(model))
        await session.commit()


__all__ = [
    "approve_library_version",
    "delete_all_library_rows",
    "ensure_library_db",
    "init_library_db",
    "library_database_url",
    "library_session",
    "load_library_db",
    "seed_library_db",
    "upsert_record",
]
