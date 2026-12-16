"""Лимиты и защита от повторного запуска платных запросов распознавания.

Счётчики хранятся рядом с проектом (или трассой) в JSON и переживают
перезапуск процесса. Каждая операция сначала резервирует единицы лимита,
затем фиксирует фактическое число запросов. Одинаковая операция не может
выполняться параллельно; после успеха повтор блокируется, пока менеджер
явно не запросит `force`.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LIMIT_DIR_NAME = "recognition_limits"
INFLIGHT_TTL_SECONDS = 1800
_LOCK = threading.RLock()


class RecognitionBudgetError(RuntimeError):
    """Базовая ошибка лимита/защиты от повторного запуска."""

    status_code = 429

    def __init__(self, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


class DuplicateRecognitionError(RecognitionBudgetError):
    status_code = 409


class RecognitionBudgetExceeded(RecognitionBudgetError):
    status_code = 429


def _scope_path(base_dir: str | Path, scope: str) -> Path:
    directory = Path(base_dir) / LIMIT_DIR_NAME
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", scope).strip("._")[:80] or "scope"
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:8]
    return directory / f"{safe}_{digest}.json"


def _empty() -> dict[str, Any]:
    return {
        "used": 0,
        "tokens": 0,
        "cost": 0.0,
        "inflight": {},
        "completed": {},
        "updated_at": None,
    }


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    ledger = _empty()
    ledger.update(data)
    if not isinstance(ledger.get("inflight"), dict):
        ledger["inflight"] = {}
    if not isinstance(ledger.get("completed"), dict):
        ledger["completed"] = {}
    return ledger


def _save(path: Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger["updated_at"] = datetime.now(UTC).isoformat()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    tmp.replace(path)


def _drop_stale(ledger: dict[str, Any], now: float) -> None:
    inflight = ledger.get("inflight") or {}
    stale = [
        key for key, item in inflight.items()
        if now - float((item or {}).get("started_at") or 0)
        > INFLIGHT_TTL_SECONDS
    ]
    for key in stale:
        inflight.pop(key, None)


def reserve(
    base_dir: str | Path,
    scope: str,
    operation_key: str,
    *,
    limit: int,
    units: int = 1,
    block_completed: bool = True,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Зарезервировать единицы лимита и защитить операцию от повтора."""
    limit = max(1, int(limit))
    units = max(0, int(units))
    path = _scope_path(base_dir, scope)
    key = str(operation_key)
    with _LOCK:
        ledger = _load(path)
        now = time.time()
        _drop_stale(ledger, now)
        if key in ledger["inflight"]:
            raise DuplicateRecognitionError(
                "Эта операция уже выполняется; дождитесь результата",
                details={"scope": scope, "operation": key},
            )
        if block_completed and key in ledger["completed"]:
            raise DuplicateRecognitionError(
                "Операция уже выполнена; повторный платный запуск заблокирован. "
                "Используйте force=true только при осознанной необходимости",
                details={
                    "scope": scope,
                    "operation": key,
                    "completed": ledger["completed"][key],
                },
            )
        if units and int(ledger.get("used") or 0) + units > limit:
            raise RecognitionBudgetExceeded(
                f"Лимит платных запросов исчерпан: использовано "
                f"{ledger.get('used')} из {limit}, запрошено {units}",
                details={
                    "scope": scope,
                    "used": int(ledger.get("used") or 0),
                    "limit": limit,
                    "requested": units,
                },
            )
        if units:
            ledger["used"] = int(ledger.get("used") or 0) + units
        ledger["inflight"][key] = {
            "units": units,
            "started_at": now,
            "metadata": metadata or {},
        }
        _save(path, ledger)
    return {
        "base_dir": str(base_dir),
        "scope": scope,
        "key": key,
        "units": units,
        "path": str(path),
    }


def complete(
    reservation: dict[str, Any],
    *,
    success: bool = True,
    requests: int | None = None,
    tokens: int = 0,
    cost: float = 0.0,
    trace_id: str | None = None,
    refund_unused: bool = True,
) -> dict[str, Any]:
    """Зафиксировать результат: вернуть неиспользованные единицы лимита."""
    base_dir = Path(str(reservation["base_dir"]))
    scope = str(reservation["scope"])
    key = str(reservation["key"])
    reserved = int(reservation.get("units") or 0)
    actual = reserved if requests is None else max(0, int(requests))
    path = _scope_path(base_dir, scope)
    with _LOCK:
        ledger = _load(path)
        entry = ledger["inflight"].pop(key, None)
        if entry is None:
            # Операцию уже закрыли (например, после ошибки) — не считаем дважды.
            return snapshot(base_dir, scope)
        if refund_unused and actual < reserved:
            ledger["used"] = max(
                0, int(ledger.get("used") or 0) - (reserved - actual)
            )
        elif actual > reserved:
            ledger["used"] = int(ledger.get("used") or 0) + (actual - reserved)
        try:
            ledger["tokens"] = int(ledger.get("tokens") or 0) + max(
                0, int(tokens or 0)
            )
        except (TypeError, ValueError):
            pass
        try:
            ledger["cost"] = round(
                float(ledger.get("cost") or 0.0) + float(cost or 0.0), 6
            )
        except (TypeError, ValueError):
            pass
        if success:
            ledger["completed"][key] = {
                "finished_at": datetime.now(UTC).isoformat(),
                "requests": actual,
                "tokens": int(tokens or 0),
                "cost": float(cost or 0.0),
                "trace_id": trace_id,
            }
        _save(path, ledger)
        return snapshot(base_dir, scope)


def snapshot(
    base_dir: str | Path,
    scope: str,
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    path = _scope_path(base_dir, scope)
    with _LOCK:
        ledger = _load(path)
        _drop_stale(ledger, time.time())
    used = int(ledger.get("used") or 0)
    result = {
        "scope": scope,
        "used": used,
        "limit": int(limit) if limit is not None else None,
        "remaining": (
            max(0, int(limit) - used) if limit is not None else None
        ),
        "tokens": int(ledger.get("tokens") or 0),
        "cost": ledger.get("cost") or 0.0,
        "inflight": len(ledger.get("inflight") or {}),
        "completed": len(ledger.get("completed") or {}),
    }
    return result


__all__ = [
    "DuplicateRecognitionError",
    "RecognitionBudgetError",
    "RecognitionBudgetExceeded",
    "complete",
    "reserve",
    "snapshot",
]
