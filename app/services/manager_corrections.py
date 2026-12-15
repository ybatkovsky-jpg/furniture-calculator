"""Измерение ручных правок менеджера после распознавания.

Считаем только реальные изменения состава в Web, не «сохранения без
изменений». Это позволяет проверять цель сокращения правок на 80 %
не по ручным отчётам, а по журналу интерфейса.
"""

from __future__ import annotations

from typing import Any

MODULE_FIELDS = (
    "type", "width", "depth", "height", "quantity",
    "facade_count", "facade_type", "drawer_count",
)
STRUCTURED_FIELDS = (
    "type", "width_mm", "height_mm", "depth_mm",
    "doors", "drawers", "shelves", "partitions",
)


def module_signature(module: dict[str, Any]) -> dict[str, Any]:
    facades = module.get("facades") or {}
    drawers = module.get("drawers") or {}
    return {
        "type": str(module.get("type") or ""),
        "width": round(float(module.get("width") or 0), 2),
        "depth": round(float(module.get("depth") or 0), 2),
        "height": round(float(module.get("height") or 0), 2),
        "quantity": int(module.get("quantity") or 0),
        "facade_count": int(facades.get("count") or 0),
        "facade_type": str(facades.get("type") or ""),
        "drawer_count": int(drawers.get("count") or 0),
    }


def diff_modules(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
) -> dict[str, Any]:
    changed_modules = 0
    changed_fields = 0
    details = []
    for index in range(max(len(before), len(after))):
        old = before[index] if index < len(before) else None
        new = after[index] if index < len(after) else None
        if old is None:
            changed_modules += 1
            changed_fields += len(MODULE_FIELDS)
            details.append({
                "module": index + 1, "change": "added",
                "fields": list(MODULE_FIELDS),
            })
            continue
        if new is None:
            changed_modules += 1
            changed_fields += len(MODULE_FIELDS)
            details.append({
                "module": index + 1, "change": "removed",
                "fields": list(MODULE_FIELDS),
            })
            continue
        old_signature = module_signature(old)
        new_signature = module_signature(new)
        fields = [
            field for field in MODULE_FIELDS
            if old_signature[field] != new_signature[field]
        ]
        if fields:
            changed_modules += 1
            changed_fields += len(fields)
            details.append({
                "module": index + 1, "change": "edited",
                "fields": fields,
            })
    return {
        "modules_before": len(before),
        "modules_after": len(after),
        "changed_modules": changed_modules,
        "changed_fields": changed_fields,
        "details": details,
    }


def _structured_values(module: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": str(module.get("class") or ""),
        "width_mm": module.get("width_mm"),
        "height_mm": module.get("height_mm"),
        "depth_mm": module.get("depth_mm"),
        "doors": len(module.get("doors") or []),
        "drawers": len(module.get("drawers") or []),
        "shelves": len(module.get("shelves") or []),
        "partitions": len(module.get("partitions") or []),
    }


def corrections_from_structured(
    raw_modules: list[dict[str, Any]],
    confirmed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Та же методика, что у реальных Web-подтверждений 65/65/27."""
    rows = []
    changed_fields = 0
    for index in range(max(len(raw_modules), len(confirmed))):
        raw = _structured_values(
            raw_modules[index] if index < len(raw_modules) else {}
        )
        got = (
            dict(confirmed[index]) if index < len(confirmed) else {}
        )
        expected = {
            "type": got.get("type"),
            "width_mm": got.get("width"),
            "height_mm": got.get("height"),
            "depth_mm": got.get("depth"),
            "doors": (got.get("facades") or {}).get("count"),
            "drawers": (got.get("drawers") or {}).get("count"),
            "shelves": got.get("shelves"),
            "partitions": got.get("partitions"),
        }
        changed = []
        for field in STRUCTURED_FIELDS:
            before, after = raw.get(field), expected.get(field)
            if field in {"doors", "drawers", "shelves"} and after is None:
                after = 0
            same = (
                bool(after) and before == after
                if field == "type"
                else before == after
            )
            if not same:
                changed.append(field)
                changed_fields += 1
        if changed:
            rows.append({
                "module_index": index + 1,
                "before": raw,
                "after": expected,
                "changed_fields": changed,
            })
    return {
        "modules_before": len(raw_modules),
        "modules_after": len(confirmed),
        "changed_modules": len(rows),
        "changed_fields": changed_fields,
        "rows": rows,
    }


__all__ = [
    "corrections_from_structured",
    "diff_modules",
    "module_signature",
]
