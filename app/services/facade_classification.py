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
    """Не превращать ящики в двери по одному лишь `door_count` модели.

    Раньше при отсутствии kind=door все ящики переименовывались в двери:
    ящичный корпус терял ящики, а смета получала лишние петли и ни одной
    направляющей. `door_count` — агрегат ответа модели и не является
    доказательством того, что именно ящики являются дверями. Функция
    оставлена для совместимости вызовов и больше ничего не меняет:
    расхождение должно оставаться видимым менеджеру в provenance/notes.
    """
    return 0
