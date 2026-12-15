"""Определение неопределённых параметров распознавания для менеджера.

Модель V2 надёжно читает габарит и фасады, но глубина корпуса, полки,
ниши, материалы и различие «дверь/фронт ящика» не выводятся из промпта.
Сервис не подставляет значения: он помечает поля как требующие
подтверждения менеджера.
"""

from __future__ import annotations

from typing import Any


def _count(value: Any) -> int:
    if isinstance(value, dict):
        try:
            return int(value.get("count") or 0)
        except (TypeError, ValueError):
            return 0
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def annotate_module(module: Any) -> list[str]:
    """Пометить поля модуля, которые нельзя считать подтверждёнными."""
    fields = set(getattr(module, "uncertain_fields", None) or [])
    width = int(getattr(module, "width", 0) or 0)
    height = int(getattr(module, "height", 0) or 0)
    if width <= 0:
        fields.add("width")
    if height <= 0:
        fields.add("height")
    facades = getattr(module, "facades", None)
    drawers = getattr(module, "drawers", None)
    facade_count = _count(facades)
    drawer_count = _count(drawers)
    if not facades:
        fields.add("facades")
    if drawer_count and facade_count:
        # V2-промпт может отмечать фронты ящиков как facades; менеджер
        # должен подтвердить, где дверь, а где ящик.
        fields.add("facade_kind")
    if not getattr(module, "shelves", 0):
        fields.add("shelves")
    if getattr(module, "niches", None) is None:
        fields.add("niches")
    if not getattr(module, "materials", None):
        fields.add("materials")
    # Глубина в V2-промпте не читается с размерной линии: группировка
    # фасадов подставляет типовую глубину.
    if str(getattr(module, "depth_source", "") or "") != "measured":
        fields.add("depth")
    module.uncertain_fields = sorted(fields)
    if fields:
        module.needs_confirmation = True
    return module.uncertain_fields


def annotate_modules(modules: list[Any]) -> list[dict[str, Any]]:
    summary = []
    for index, module in enumerate(modules):
        fields = annotate_module(module)
        if fields:
            summary.append({
                "index": index,
                "module_id": getattr(module, "module_id", None),
                "type": getattr(module, "type", None),
                "uncertain_fields": fields,
                "needs_confirmation": True,
            })
    return summary


def confirmation_questions(modules: list[Any]) -> list[str]:
    questions = []
    for index, module in enumerate(modules, start=1):
        fields = getattr(module, "uncertain_fields", None) or []
        if fields:
            questions.append(
                f"Модуль {index} ({getattr(module, 'type', '?')}): "
                "подтвердите " + ", ".join(fields)
            )
    return questions


__all__ = [
    "annotate_module",
    "annotate_modules",
    "confirmation_questions",
]
