"""P2.1: подбор конструктивного модуля из библиотеки."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LIBRARY_PATH = Path("docs/module_library_2026-12-13.json")


def load_library(path: Path = LIBRARY_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("modules") or [])


def _dimensions(module: Any) -> tuple[float, float, float]:
    return (
        float(getattr(module, "width", 0) or 0),
        float(getattr(module, "depth", 0) or 0),
        float(getattr(module, "height", 0) or 0),
    )


def _facades(module: Any) -> tuple[int, str]:
    facades = getattr(module, "facades", None) or {}
    return int(facades.get("count") or 0), str(facades.get("type") or "doors")


def _drawers(module: Any) -> int:
    drawers = getattr(module, "drawers", None) or {}
    return int(drawers.get("count") or 0)


def score_module(entry: dict[str, Any], module: Any) -> float:
    """0…1: тип, фасады, ящики, габариты; подтверждённые получают бонус."""
    if entry.get("functional_type") != getattr(module, "type", None):
        return 0.0
    width, depth, height = _dimensions(module)
    dims = entry.get("dimensions") or {}
    score = 0.55
    for actual, key, weight in (
        (width, "width_mm", 0.15),
        (depth, "depth_mm", 0.1),
        (height, "height_mm", 0.1),
    ):
        expected = float(dims.get(key) or 0)
        if expected <= 0:
            continue
        score += weight * max(0.0, 1 - abs(actual - expected) / expected)
    doors, _facade_type = _facades(module)
    expected_doors = int((entry.get("facades") or {}).get("count") or 0)
    if doors == expected_doors:
        score += 0.07
    if _drawers(module) == int((entry.get("drawers") or {}).get("count") or 0):
        score += 0.03
    if entry.get("confirmed"):
        score += 0.1
    return round(min(1.0, score), 4)


def ranked_modules(module: Any, limit: int = 3) -> list[dict[str, Any]]:
    library = load_library()
    ranked = sorted(
        ((score_module(entry, module), entry) for entry in library),
        key=lambda item: item[0],
        reverse=True,
    )
    return [
        {**entry, "score": score}
        for score, entry in ranked[:limit]
        if score >= 0.6
    ]


def best_module(module: Any) -> dict[str, Any] | None:
    ranked = ranked_modules(module, limit=1)
    return ranked[0] if ranked else None


def apply_best(module: Any) -> dict[str, Any] | None:
    """Применить найденный шаблон к модулю, сохранив распознанные габариты."""
    entry = best_module(module)
    if entry is None:
        return None
    module.template_key = str(entry["id"])
    module.construction = dict(entry.get("construction") or {})
    module.assumptions = list(
        dict.fromkeys(
            list(getattr(module, "assumptions", []) or [])
            + list(entry.get("assumptions") or [])
            + [f"подобран модуль {entry['id']} (сходство {entry['score']:.0%})"]
        )
    )
    module.needs_confirmation = not bool(entry.get("confirmed"))
    from app.services.module_adaptation import adapt_module

    adaptation_notes = adapt_module(module)
    if adaptation_notes:
        module.assumptions = list(
            dict.fromkeys(list(module.assumptions) + adaptation_notes)
        )
        module.needs_confirmation = True
    from app.services.module_validation import validate_module

    issues = validate_module(module, entry)
    if issues:
        module.assumptions = list(
            dict.fromkeys(list(module.assumptions) + issues)
        )
        module.needs_confirmation = True
    return entry
