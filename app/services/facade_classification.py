"""P3: согласование kind с заявленным числом дверей."""

from __future__ import annotations

from typing import Any


def _kind(facade: Any) -> str:
    if isinstance(facade, dict):
        return str(facade.get("element_kind") or facade.get("kind") or "door").lower()
    return str(getattr(facade, "element_kind", "door") or "door").lower()


def _set_kind(facade: Any, value: str) -> None:
    if isinstance(facade, dict):
        facade["element_kind"] = value
    else:
        facade.element_kind = value


def correct_missing_doors(facades: list[Any], door_count: int) -> int:
    """Если модель заявила двери, но kind=door нет — восстановить по count.

    Осторожное правило: только при полном отсутствии дверей. Возвращает
    число исправленных элементов; 0 — ничего не менялось.
    """
    if door_count <= 0 or not facades:
        return 0
    if any(_kind(item) in {"door", "glass"} for item in facades):
        return 0
    candidates = [item for item in facades if _kind(item) == "drawer"]
    corrected = 0
    for item in candidates:
        if corrected >= door_count:
            break
        _set_kind(item, "door")
        corrected += 1
    return corrected
