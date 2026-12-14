"""Заказы и версии КП в существующей SQLite-базе.

Замена JSON-файла: транзакции, история, снимок прайса/политики.
Старый data/orders.json импортируется один раз.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import settings

DEFAULT_DB = Path("data/furniture.db")


def db_path(database_url: str | None = None) -> Path:
    url = database_url or settings.database_url
    if url.startswith("sqlite"):
        raw = url.split("///", 1)[-1].split("?", 1)[0]
        return Path(raw)
    return DEFAULT_DB


def _connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS orders ("
        "id TEXT PRIMARY KEY, customer TEXT, property TEXT, rooms TEXT,"
        "products TEXT NOT NULL, settings TEXT, totals TEXT NOT NULL,"
        "price_version TEXT, policy_version TEXT, owner TEXT DEFAULT '',"
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(orders)")}
    if "owner" not in cols:
        conn.execute("ALTER TABLE orders ADD COLUMN owner TEXT DEFAULT ''")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS order_approvals ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL,"
        "version_no INTEGER NOT NULL, snapshot TEXT NOT NULL, approved_by TEXT,"
        "created_at TEXT NOT NULL, UNIQUE(order_id, version_no),"
        "FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS order_versions ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL,"
        "version_no INTEGER NOT NULL, snapshot TEXT NOT NULL, reason TEXT,"
        "created_at TEXT NOT NULL,"
        "UNIQUE(order_id, version_no),"
        "FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE)"
    )
    return conn


def _dump(value: Any) -> str:
    return json.dumps(value or {}, ensure_ascii=False)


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
) -> dict[str, Any]:
    oid = order_id or uuid.uuid4().hex
    now = datetime.now(UTC).isoformat()
    conn = _connect(database_path)
    try:
        with conn:
            exists = conn.execute("SELECT id FROM orders WHERE id=?", (oid,)).fetchone()
            version = conn.execute(
                "SELECT COALESCE(MAX(version_no),0)+1 FROM order_versions WHERE order_id=?",
                (oid,),
            ).fetchone()[0]
            meta = meta or {}
            if exists:
                conn.execute(
                    "UPDATE orders SET customer=?, property=?, rooms=?, products=?, settings=?,"
                    "totals=?, price_version=?, policy_version=?, owner=?, updated_at=? WHERE id=?",
                    (_dump(meta.get("customer")), _dump(meta.get("property")),
                     _dump(meta.get("rooms")), _dump(products), _dump(meta.get("payload")),
                     _dump(totals), price_version, policy_version, owner, now, oid),
                )
            else:
                conn.execute(
                    "INSERT INTO orders(id,customer,property,rooms,products,settings,totals,"
                    "price_version,policy_version,owner,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, _dump(meta.get("customer")), _dump(meta.get("property")),
                     _dump(meta.get("rooms")), _dump(products), _dump(meta.get("payload")),
                     _dump(totals), price_version, policy_version, owner, now, now),
                )
            snapshot = {"version": version, "created_at": now, "reason": reason,
                        "products": products, "totals": totals,
                        "price_version": price_version, "policy_version": policy_version,
                        "meta": meta}
            conn.execute(
                "INSERT INTO order_versions(order_id,version_no,snapshot,reason,created_at)"
                " VALUES(?,?,?,?,?)",
                (oid, version, _dump(snapshot), reason, now),
            )
    finally:
        conn.close()
    return load_order(oid, database_path=database_path) or {}


def load_order(order_id: str, *, database_path: Path | None = None) -> dict[str, Any] | None:
    conn = _connect(database_path)
    try:
        row = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if row is None:
            return None
        versions = conn.execute(
            "SELECT snapshot FROM order_versions WHERE order_id=? ORDER BY version_no",
            (order_id,),
        ).fetchall()
        try:
            owner = row["owner"] or "local"
        except (IndexError, KeyError):
            owner = "local"
        return {
            "id": row["id"],
            "products": json.loads(row["products"]),
            "customer": json.loads(row["customer"] or "{}"),
            "property": json.loads(row["property"] or "{}"),
            "rooms": json.loads(row["rooms"] or "[]"),
            "totals": json.loads(row["totals"]),
            "price_version": row["price_version"],
            "policy_version": row["policy_version"],
            "owner": owner,
            "meta": {"payload": json.loads(row["settings"] or "{}"),
                     "customer": json.loads(row["customer"] or "{}"),
                     "property": json.loads(row["property"] or "{}"),
                     "rooms": json.loads(row["rooms"] or "[]")},
            "versions": [json.loads(v["snapshot"]) for v in versions],
        }
    finally:
        conn.close()


def list_versions(order_id: str, *, database_path: Path | None = None) -> list[dict[str, Any]]:
    order = load_order(order_id, database_path=database_path)
    return list(order.get("versions", [])) if order else []


def migrate_json(path: Path = Path("data/orders.json"), *, database_path: Path | None = None) -> int:
    """Один раз перенести старый JSON-стор в БД. Возвращает число заказов."""
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    count = 0
    for oid, order in (data.get("orders") or {}).items():
        save_order(
            oid, order.get("products") or [], totals=order.get("totals") or {},
            price_version=order.get("price_version") or "",
            policy_version=order.get("policy_version") or "1.0",
            reason="json-import", meta=order.get("meta") or {},
            database_path=database_path,
        )
        count += 1
    path.rename(path.with_suffix(".json.migrated"))
    return count


def list_orders(owner: str | None = "local", *, database_path: Path | None = None) -> list[dict[str, Any]]:
    conn = _connect(database_path)
    try:
        if owner is None:
            rows = conn.execute(
                "SELECT id, products, updated_at, price_version, policy_version FROM orders"
                " ORDER BY updated_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, products, updated_at, price_version, policy_version FROM orders"
                " WHERE COALESCE(owner,'local')=? ORDER BY updated_at DESC", (owner,)
            ).fetchall()
        return [{"id": r["id"], "products": len(json.loads(r["products"])),
                 "updated_at": r["updated_at"], "price_version": r["price_version"],
                 "policy_version": r["policy_version"]} for r in rows]
    finally:
        conn.close()


def approve_order(order_id: str, version_no: int, snapshot: dict[str, Any],
                  approved_by: str = "manager", *, database_path: Path | None = None) -> dict[str, Any]:
    """Зафиксировать утверждённый КП; повторная версия не перезаписывается."""
    now = datetime.now(UTC).isoformat()
    conn = _connect(database_path)
    try:
        with conn:
            existing = conn.execute(
                "SELECT snapshot FROM order_approvals WHERE order_id=? AND version_no=?",
                (order_id, version_no),
            ).fetchone()
            if existing:
                return json.loads(existing["snapshot"])
            conn.execute(
                "INSERT INTO order_approvals(order_id,version_no,snapshot,approved_by,created_at)"
                " VALUES(?,?,?,?,?)",
                (order_id, version_no, _dump(snapshot), approved_by, now),
            )
    finally:
        conn.close()
    return get_approval(order_id, database_path=database_path) or {}


def get_approval(order_id: str, *, database_path: Path | None = None) -> dict[str, Any] | None:
    conn = _connect(database_path)
    try:
        row = conn.execute(
            "SELECT snapshot FROM order_approvals WHERE order_id=? ORDER BY version_no DESC LIMIT 1",
            (order_id,),
        ).fetchone()
        return json.loads(row["snapshot"]) if row else None
    finally:
        conn.close()


def backup_database(target: Path | None = None, *, database_path: Path | None = None) -> Path | None:
    """Согласованная резервная копия SQLite перед изменениями."""
    source = database_path or db_path()
    if not source.exists():
        return None
    target = target or Path("data/backups") / f"furniture-{datetime.now(UTC):%Y%m%d-%H%M%S}.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(source, timeout=10)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    return target
