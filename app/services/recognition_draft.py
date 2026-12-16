"""Scale-independent recognition observations.

Observations are not physical carcasses. No guessed metric dimensions,
calculation approval, or automatic merging is performed here.
"""
from __future__ import annotations

from copy import deepcopy
from math import isfinite
from typing import Any


def _positive_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) and number > 0 else None


def build_unscaled_draft(data: dict[str, Any]) -> dict[str, Any]:
    """Preserve the model response without manufacturing metric dimensions."""
    facades = data.get("facades")
    if not isinstance(facades, list):
        facades = []
    raw_modules = data.get("modules")
    if not isinstance(raw_modules, list):
        raw_modules = []
    draft = {
        "status": "needs_dimensions",
        "scale_ok": False,
        "can_issue_kp": False,
        "requires_manager_confirmation": True,
        "total_width_mm": None,
        "observations": deepcopy(facades),
        "observation_count": len(facades),
        "module_candidates": deepcopy(raw_modules),
        "module_candidate_count": len(raw_modules),
        "observations_are_not_modules": True,
        "reported_heights_mm": deepcopy(data.get("heights_mm") or {}),
        "drawer_indices": deepcopy(data.get("drawer_indices") or []),
        "drawer_counts": deepcopy(data.get("drawer_counts") or {}),
        "glass_indices": deepcopy(data.get("has_glass_facades") or []),
        "model_notes": str(data.get("notes") or ""),
        "unresolved": ["total_width_mm", "carcass_boundaries", "depth_mm"],
        "raw_observation": deepcopy(data),
    }
    # Геометрия объектов не зависит от метрического масштаба: корпуса и
    # дочерние элементы определяются уже здесь и не ждут размерной линии.
    try:
        from app.services.observation_grouping import group_raw_observation

        groups, accounting = group_raw_observation(data)
        draft["objects"] = []
        for number, group in enumerate(groups, start=1):
            item = group.as_draft()
            item["id"] = f"C{number}"
            item["width_mm"] = None
            item["height_mm"] = None
            item["depth_mm"] = None
            draft["objects"].append(item)
        draft["observation_accounting"] = accounting
    except Exception:  # noqa: BLE001 — черновик важнее диагностики
        draft["objects"] = []
    return draft


def confirmed_width(value: Any) -> float | None:
    """Missing/invalid width is not a scale anchor."""
    return _positive_number(value)
