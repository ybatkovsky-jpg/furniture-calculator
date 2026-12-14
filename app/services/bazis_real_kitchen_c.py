"""Контур C REAL-KITCHEN-02: распознавание → модули → деталировка → расчёт.

Контур использует только существующий конвейер:

1. результат распознавания (VLM/CV) с модулями;
2. проверка и отбраковка не-корпусных/неполных модулей;
3. выбор материалов комплектации из проверенного правила ``select_tier``;
4. ``calculate_full_cost`` — единственный путь количеств, BOM и раскроя;
5. итог помечается предварительным, если распознавание критично или
   требует подтверждения. Цена клиенту в таком случае блокируется.

Никаких ручных координат или «дорисовки» модулей здесь нет.
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONTOUR = "C"
RECOGNITION_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02" / "recognition_vlm.json"
)

NON_CABINET_TYPES = {
    "fridge", "refrigerator", "hood", "countertop", "stove", "hob",
    "sink", "dishwasher", "microwave", "oven", "appliance", "wall",
    "window", "door",
}


def load_recognition(path: str | Path | None = None) -> dict:
    target = Path(path) if path is not None else RECOGNITION_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("modules"), list):
        raise TypeError("результат распознавания не содержит modules")
    return data


def _positive(value: Any) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def normalize_modules(recognition: dict) -> dict:
    """Оставить только корпусные модули с положительными габаритами."""
    modules: list[dict] = []
    excluded: list[dict] = []
    for index, source in enumerate(recognition.get("modules") or []):
        if not isinstance(source, dict):
            excluded.append({"index": index, "reason": "invalid_module_record"})
            continue
        module = deepcopy(source)
        module_type = str(module.get("type") or "").strip().casefold()
        if module_type in NON_CABINET_TYPES:
            excluded.append({
                "index": index, "type": module_type,
                "reason": "non_cabinet_element",
            })
            continue
        width = _positive(
            module.get("width") or module.get("width_mm")
        )
        depth = _positive(
            module.get("depth") or module.get("depth_mm")
        )
        height = _positive(
            module.get("height") or module.get("height_mm")
        )
        if not (width and depth and height):
            excluded.append({
                "index": index, "type": module_type,
                "reason": "missing_or_invalid_dimensions",
            })
            continue
        module.update({
            "width": width, "depth": depth, "height": height,
            "type": module_type or "lower_base",
            "module_id": str(module.get("id") or f"rec-{index + 1}"),
        })
        modules.append(module)
    meta = recognition.get("meta") or {}
    return {
        "modules": modules,
        "excluded": excluded,
        "quality_flags": list(meta.get("quality_flags") or []),
        "critical": bool(meta.get("critical")),
        "quality_score": meta.get("quality_score"),
        "needs_confirmation": any(
            bool(module.get("needs_confirmation")) for module in modules
        ),
    }


def _selection_payload(selection) -> dict | None:
    entry = selection.entry if selection else None
    if entry is None:
        return None
    return {
        "id": entry.id,
        "name": entry.name,
        "price": entry.price,
        "price_unit": entry.unit,
        "thickness_mm": entry.thickness_mm,
        "brand": entry.brand,
        "sheet_width_mm": (
            entry.sheet_format_mm[0] if entry.sheet_format_mm else None
        ),
        "sheet_height_mm": (
            entry.sheet_format_mm[1] if entry.sheet_format_mm else None
        ),
    }


def selections_for_c(catalog: dict[str, list[dict]], tier_key: str) -> dict:
    """Материалы/фурнитура выбранной комплектации в формате calc_engine."""
    from app.services.bazis_tier_estimate import select_tier

    selections = select_tier(catalog, tier_key)
    materials = {
        role: _selection_payload(selections.get(role))
        for role in ("ldsp", "facades", "edge")
    }
    materials = {key: value for key, value in materials.items() if value}
    hardware = {}
    for role in ("hinges", "drawers", "handles"):
        payload = _selection_payload(selections.get(role))
        if payload:
            hardware[role] = {
                "id": payload["id"], "name": payload["name"],
                "price": payload["price"],
            }
    return {"materials": materials, "hardware": hardware,
            "selections": selections}


def estimate_contour_c(
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    recognition: dict | None = None,
    tier_key: str = "standard",
    job_id: str = "real-kitchen-02-c",
    library_index: str | Path | None = None,
) -> dict:
    """Автоматический контур C: распознавание → модули → BOM → смета."""
    recognition = recognition if recognition is not None else load_recognition()
    normalized = normalize_modules(recognition)
    if not normalized["modules"]:
        return {
            "contour": CONTOUR,
            "status": "blocked",
            "complete": False,
            "recognition": normalized,
            "modules": [],
            "detailing": {"modules": [], "parts_total": 0},
            "missing_prices": ["нет корпусных модулей после распознавания"],
            "blocking_reasons": ["распознавание не дало корпусных модулей"],
            "client_price": {
                "available": False, "status": "blocked",
                "amount_cash": None, "amount_noncash": None,
                "blocking_reasons": ["нет корпусных модулей"],
            },
        }
    from app.services.bazis_real_kitchen_library_review import (
        candidates_for_module,
    )
    index_path = Path(library_index) if library_index is not None else None
    library_selection = {
        "mechanism": "scripts.bazis_module_selector.discover (контур B)",
        "all_selected_reviewed": False,
        "modules": [
            candidates_for_module(module, index=index_path, limit=3)
            for module in normalized["modules"]
        ],
    }
    selected = selections_for_c(catalog, tier_key)
    from app.services.calc_engine import calculate_full_cost

    result = calculate_full_cost(
        normalized["modules"],
        selected["materials"],
        selected["hardware"],
        [],
        settings=policy.as_dict() if hasattr(policy, "as_dict") else None,
        price_book=None,
    )
    detailing = []
    parts_total = 0
    for module_bom in result.bom:
        parts = []
        for part in module_bom.parts:
            try:
                parts.append(asdict(part))
            except TypeError:
                parts.append({"name": getattr(part, "name", None)})
        parts_total += len(parts)
        detailing.append({
            "module_id": module_bom.module_id,
            "module_type": module_bom.module_type,
            "width_mm": module_bom.width_mm,
            "depth_mm": module_bom.depth_mm,
            "height_mm": module_bom.height_mm,
            "quantity": module_bom.quantity,
            "parts": parts,
            "lines_total": len(module_bom.lines),
        })
    critical = normalized["critical"] or normalized["needs_confirmation"]
    blocking = list(result.blocking_reasons or [])
    blocking.extend(
        reason for reason in result.missing_prices or []
        if reason not in blocking
    )
    if normalized["critical"]:
        blocking.append("распознавание критично: покрытие/размерная цепочка не сходятся")
    if normalized["needs_confirmation"]:
        blocking.append("модули распознавания требуют подтверждения технолога")
    blocking = list(dict.fromkeys(blocking))
    available = bool(result.can_issue_kp) and not critical and not blocking
    cost_breakdown = result.cost_breakdown
    return {
        "contour": CONTOUR,
        "job_id": job_id,
        "status": "preliminary",
        "complete": available,
        "recognition": normalized,
        "modules": normalized["modules"],
        "library_selection": library_selection,
        "detailing": {
            "modules": detailing,
            "parts_total": parts_total,
            "lines_total": sum(len(bom.lines) for bom in result.bom),
        },
        "financial": {
            "material_cost": result.material_cost,
            "edge_cost": result.edge_cost,
            "facade_cost": result.facade_cost,
            "hardware_cost": result.hardware_cost,
            "glass_cost": result.glass_cost,
            "countertop_cost": result.countertop_cost,
            "accessories_cost": result.accessories_cost,
            "cost_price": getattr(cost_breakdown, "cost_price", None),
            "final_cash": result.total_cash,
            "final_noncash": result.total_noncash,
        },
        "bom_lines": sum(len(bom.lines) for bom in result.bom),
        "missing_prices": list(result.missing_prices or []),
        "warnings": list(result.warnings or []),
        "blocking_reasons": blocking,
        "client_price": {
            "available": available,
            "status": "available" if available else "blocked",
            "amount_cash": result.total_cash if available else None,
            "amount_noncash": result.total_noncash if available else None,
            "diagnostic_amount_cash": result.total_cash,
            "diagnostic_amount_noncash": result.total_noncash,
            "blocking_reasons": blocking,
        },
    }


__all__ = [
    "CONTOUR",
    "NON_CABINET_TYPES",
    "RECOGNITION_PATH",
    "estimate_contour_c",
    "load_recognition",
    "normalize_modules",
    "selections_for_c",
]
