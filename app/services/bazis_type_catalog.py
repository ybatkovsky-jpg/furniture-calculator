"""Универсальный каталог конструктивных типов рабочей библиотеки.

Каталог строится из опубликованных записей ``library.json``: тип берётся
из ``functional_type`` (или выводится из набора элементов), допустимые
диапазоны — из фактических размеров и элементов конструкций, а пределы
адаптации — из истории ``source_construction``/``dimensions_mm``.

Здесь нет списка L1…T1: идентификаторы конструкций являются только
данными каталога.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.services.bazis_working_library import LIBRARY_PATH, load_library

TYPE_ALIASES = {
    "lower": "lower_base",
    "lower_drawer": "lower_drawers",
    "drawer_base": "lower_drawers",
    "drawer_unit": "lower_drawers",
    "upper_base": "upper",
    "penal": "tall_fridge",
    "tall": "tall_fridge",
    "tall_unit": "tall_fridge",
    "vitrine": "upper_glass",
}

DIMENSION_KEYS = ("width_mm", "height_mm", "depth_mm")


def requested_features(module: dict[str, Any]) -> dict[str, Any]:
    """Что менеджер/распознавание просит по фасадам и наполнению."""
    facades = module.get("facades")
    facades = facades if isinstance(facades, dict) else {}
    drawers = module.get("drawers")
    drawers = drawers if isinstance(drawers, dict) else {}
    result: dict[str, Any] = {}
    if "count" in facades:
        try:
            result["doors"] = int(facades.get("count") or 0)
        except (TypeError, ValueError):
            pass
    if facades.get("type"):
        result["facade_type"] = str(facades["type"])
    if "count" in drawers:
        try:
            result["drawers"] = int(drawers.get("count") or 0)
        except (TypeError, ValueError):
            pass
    for source, target in (
        ("shelves", "shelves"),
        ("niches", "niches"),
        ("partitions", "partitions"),
    ):
        if module.get(source) is not None:
            try:
                result[target] = int(module[source])
            except (TypeError, ValueError):
                pass
    if module.get("has_glass") or module.get("glass") is True:
        result["glass"] = True
    return result


def feature_mismatches(
    requested: dict[str, Any], features: dict[str, Any]
) -> list[str]:
    mismatches: list[str] = []
    if "doors" in requested:
        actual = int(features.get("doors") or 0)
        if requested["doors"] != actual:
            mismatches.append(
                f"дверей: просили {requested['doors']}, у конструкции {actual}"
            )
    if "drawers" in requested:
        actual = int(features.get("drawers") or 0)
        if requested["drawers"] != actual:
            mismatches.append(
                f"ящиков: просили {requested['drawers']}, "
                f"у конструкции {actual}"
            )
    if "shelves" in requested:
        actual = int(features.get("shelves") or 0) + int(
            features.get("glass_shelves") or 0
        )
        if requested["shelves"] != actual:
            mismatches.append(
                f"полок: просили {requested['shelves']}, "
                f"у конструкции {actual}"
            )
    if "partitions" in requested:
        actual = int(features.get("partitions") or 0)
        if requested["partitions"] != actual:
            mismatches.append(
                f"перегородок: просили {requested['partitions']}, "
                f"у конструкции {actual}"
            )
    if requested.get("glass"):
        actual = int(features.get("glass_panels") or 0) + int(
            features.get("glass_shelves") or 0
        )
        if actual <= 0:
            mismatches.append("просили стекло, у конструкции стекла нет")
    if requested.get("facade_type") == "glass" and not (
        int(features.get("glass_panels") or 0) > 0
    ):
        mismatches.append("просили стеклянные фасады, у конструкции их нет")
    return mismatches


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _dims(record: dict) -> dict[str, float | None]:
    source = record.get("dimensions_mm") or record.get("measured_mm") or {}
    return {
        "width_mm": _num(source.get("width") or source.get("width_mm")),
        "height_mm": _num(source.get("height") or source.get("height_mm")),
        "depth_mm": _num(source.get("depth") or source.get("depth_mm")),
    }


def _features(record: dict) -> dict[str, int]:
    raw = (record.get("elements") or {}).get("features") or {}
    result = {}
    for key, value in raw.items():
        try:
            result[key] = int(value)
        except (TypeError, ValueError):
            result[key] = 0
    return result


def infer_type(record: dict) -> str:
    functional = str(record.get("functional_type") or "").strip()
    if functional:
        return functional
    features = _features(record)
    dims = _dims(record)
    height = dims.get("height_mm") or 0
    depth = dims.get("depth_mm") or 0
    if features.get("drawers") or features.get("drawer_box_panels"):
        return "lower_drawers"
    if features.get("glass_shelves") or features.get("glass_panels"):
        return "upper_glass"
    if height >= 1800:
        return "tall_fridge"
    if height <= 1000 and depth < 450:
        return "upper"
    if height <= 1000 and not features.get("doors"):
        return "lower_oven"
    return "lower_base"


def _source_size(name: str | None) -> tuple[float, float, float] | None:
    """Размер из имени библиотечного фрагмента вида ``ШН720х550х700``.

    Возвращает (height, depth, width) в миллиметрах.
    """
    match = re.search(r"(\d{2,5})\s*[хx]\s*(\d{2,5})\s*[хx]\s*(\d{2,5})", str(name or ""))
    if not match:
        return None
    return tuple(float(group) for group in match.groups())  # type: ignore[return-value]


def _height_delta(operation: str) -> float:
    match = re.search(
        r"высот[а-яa-z]*\s*([+-]?\d+)", operation, re.IGNORECASE
    )
    return abs(float(match.group(1))) if match else 0.0


def _adaptation_history(record: dict) -> dict[str, float]:
    dims = _dims(record)
    source = record.get("source_construction") or {}
    operation = str(source.get("operation") or "")
    source_dims = _source_size(source.get("name"))
    history = {"width_mm": 0.0, "height_mm": _height_delta(operation), "depth_mm": 0.0}
    if source_dims is not None:
        _src_h, src_d, src_w = source_dims
        if dims["width_mm"] and src_w:
            history["width_mm"] = abs(dims["width_mm"] - src_w)
        if dims["depth_mm"] and src_d:
            history["depth_mm"] = abs(dims["depth_mm"] - src_d)
    return history


def _range(values: list[float]) -> dict[str, float] | None:
    clean = [float(value) for value in values if value is not None]
    if not clean:
        return None
    return {"min": min(clean), "max": max(clean)}


def build_type_catalog(library: dict | None = None) -> dict[str, Any]:
    library = library if library is not None else load_library()
    records = [
        row for row in (library.get("constructions") or [])
        if row.get("real_module_id")
    ]
    types: dict[str, dict[str, Any]] = {}
    constructions: list[dict[str, Any]] = []
    for record in records:
        dims = _dims(record)
        features = _features(record)
        type_key = infer_type(record)
        construction = {
            "id": record.get("real_module_id") or record.get("id"),
            "record_id": record.get("id"),
            "type": type_key,
            "title": record.get("title"),
            "dimensions_mm": dims,
            "features": features,
            "b3d_file": record.get("b3d_file"),
            "b3d_sha256": record.get("b3d_sha256"),
            "version": record.get("version"),
            "approval_status": record.get("approval_status"),
            "adaptation_history_mm": _adaptation_history(record),
        }
        constructions.append(construction)
        entry = types.setdefault(type_key, {
            "type": type_key,
            "constructions": [],
            "observed_dimensions_mm": {},
            "observed_features": {},
            "adaptation_history_mm": {},
        })
        entry["constructions"].append(construction["id"])
        for key in DIMENSION_KEYS:
            entry["observed_dimensions_mm"].setdefault(key, []).append(
                dims.get(key)
            )
        for key, value in features.items():
            entry["observed_features"].setdefault(key, []).append(value)
        for key, value in construction["adaptation_history_mm"].items():
            entry["adaptation_history_mm"][key] = max(
                entry["adaptation_history_mm"].get(key, 0.0), value
            )

    for entry in types.values():
        limits = dict(entry["adaptation_history_mm"])
        observed = entry["observed_dimensions_mm"]
        allowed: dict[str, dict[str, float]] = {}
        for key in DIMENSION_KEYS:
            values = [value for value in observed.get(key, []) if value is not None]
            if not values:
                continue
            limit = float(limits.get(key, 0.0))
            allowed[key] = {
                "min": round(min(values) - limit, 2),
                "max": round(max(values) + limit, 2),
                "observed_min": round(min(values), 2),
                "observed_max": round(max(values), 2),
                "adaptation_limit_mm": limit,
            }
        entry["allowed_dimensions_mm"] = allowed
        entry["observed_dimensions_mm"] = {
            key: sorted({round(value, 2) for value in values if value is not None})
            for key, values in observed.items()
        }
        entry["observed_features"] = {
            key: sorted(set(values))
            for key, values in entry["observed_features"].items()
        }
        entry["allowed_operations"] = [
            f"resize_{key.replace('_mm', '')}"
            for key in DIMENSION_KEYS
            if limits.get(key, 0) > 0
        ] + ["change_material", "change_finish"]
    return {
        "schema_version": 1,
        "source": str(LIBRARY_PATH),
        "constructions": constructions,
        "types": types,
        "note": (
            "Каталог выводится из library.json. Диапазоны адаптации — "
            "наблюдённые размеры плюс история source_construction."
        ),
    }


def normalize_type(module_type: str | None) -> str:
    key = str(module_type or "").strip().casefold()
    return TYPE_ALIASES.get(key, key)


def find_candidates(
    catalog: dict[str, Any],
    module: dict[str, Any],
    *,
    limit: int = 3,
    strict_features: bool = False,
) -> list[dict[str, Any]]:
    """Подобрать конструкции того же типа и оценить допустимость адаптации."""
    type_key = normalize_type(module.get("type"))
    entry = (catalog.get("types") or {}).get(type_key)
    if not entry:
        return []
    target = {
        "width_mm": _num(module.get("width") or module.get("width_mm")),
        "height_mm": _num(module.get("height") or module.get("height_mm")),
        "depth_mm": _num(module.get("depth") or module.get("depth_mm")),
    }
    by_id = {
        row["id"]: row for row in catalog.get("constructions") or []
    }
    requested = requested_features(module)
    allowed = entry.get("allowed_dimensions_mm") or {}
    candidates = []
    for construction_id in entry["constructions"]:
        construction = by_id.get(construction_id)
        if not construction:
            continue
        deltas = {}
        reasons = []
        score = 0.0
        for key in DIMENSION_KEYS:
            desired = target.get(key)
            actual = (construction.get("dimensions_mm") or {}).get(key)
            if desired is None or actual is None:
                deltas[key] = None
                continue
            delta = desired - actual
            deltas[key] = round(delta, 2)
            score += abs(delta)
            bounds = allowed.get(key)
            if bounds and not (
                bounds["min"] - 0.5 <= desired <= bounds["max"] + 0.5
            ):
                reasons.append(
                    f"{key}: {desired:g} вне диапазона "
                    f"{bounds['min']:g}…{bounds['max']:g}"
                )
        features = construction.get("features") or {}
        mismatches = feature_mismatches(requested, features)
        if strict_features:
            reasons.extend(mismatches)
        candidates.append({
            "construction_id": construction_id,
            "type": type_key,
            "dimensions_mm": construction["dimensions_mm"],
            "deltas_mm": deltas,
            "score": round(score, 2),
            "status": "exact" if score == 0 and not reasons else (
                "adaptable" if not reasons else "blocked"
            ),
            "delays": reasons,
            "b3d_file": construction.get("b3d_file"),
            "features": construction.get("features"),
            "adaptation_history_mm": construction.get("adaptation_history_mm"),
            "requested_features": requested,
            "feature_mismatches": mismatches,
            "feature_match": not mismatches,
        })
    candidates.sort(key=lambda row: (row["score"], row["construction_id"]))
    return candidates[: max(1, int(limit))]


def catalog_json(library: dict | None = None) -> str:
    return json.dumps(
        build_type_catalog(library), ensure_ascii=False, indent=1
    )


__all__ = [
    "DIMENSION_KEYS",
    "TYPE_ALIASES",
    "build_type_catalog",
    "catalog_json",
    "find_candidates",
    "infer_type",
    "normalize_type",
]
