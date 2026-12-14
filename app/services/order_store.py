"""Хранение заказов и версий КП без второго расчёта.

Файл — локальный JSON; снимок фиксирует состав и версии прайса/политики.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STORE = Path("data/orders.json")


def _load() -> dict[str, Any]:
    if not STORE.exists():
        return {"orders": {}}
    return json.loads(STORE.read_text(encoding="utf-8"))


def _save(data: dict[str, Any]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_order(
    order_id: str | None,
    products: list[dict[str, Any]],
    *,
    totals: dict[str, Any],
    price_version: str = "",
    policy_version: str = "1.0",
    reason: str = "save",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Сохранить/обновить заказ и создать версию расчёта."""
    data = _load()
    oid = order_id or uuid.uuid4().hex
    versions = data["orders"].get(oid, {}).get("versions", [])
    version = len(versions) + 1
    snapshot = {
        "version": version,
        "created_at": datetime.now(UTC).isoformat(),
        "reason": reason,
        "products": products,
        "totals": totals,
        "price_version": price_version,
        "policy_version": policy_version,
    }
    data["orders"][oid] = {
        "id": oid,
        "products": products,
        "totals": totals,
        "price_version": price_version,
        "policy_version": policy_version,
        "meta": meta or {},
        "versions": versions + [snapshot],
    }
    _save(data)
    return data["orders"][oid]


def load_order(order_id: str) -> dict[str, Any] | None:
    return _load()["orders"].get(order_id)


def list_versions(order_id: str) -> list[dict[str, Any]]:
    order = load_order(order_id)
    return list(order.get("versions", [])) if order else []
