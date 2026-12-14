"""Проверка совместимости фурнитуры по фактическим характеристикам.

Высоты фасада недостаточно: петля должна выдерживать массу двери, подходить
к материалу фасада и типу открывания, а её характеристики должны быть
подтверждены производителем. Неизвестные поля не считаются совместимыми:
результат будет `unverified`, а не «похоже, подходит».
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any


def _get(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, Mapping):
        return source.get(key, default)
    return getattr(source, key, default)


def _metadata(source: Any) -> dict:
    value = _get(source, "metadata_json", None)
    if value is None:
        value = _get(source, "metadata", None)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _text(value: Any) -> str:
    return " ".join(str(value or "").casefold().replace("ё", "е").split())


def door_mass_kg(
    door: Mapping[str, Any],
    facade_entry: Any | None = None,
) -> tuple[float | None, list[str]]:
    """Масса двери по явному значению или объёму и плотности материала.

    Плотность берётся только из подтверждённых метаданных позиции фасада
    (`density_kg_m3`). Типовая плотность ЛДСП/МДФ не подставляется.
    """
    explicit = _number(door.get("mass_kg"))
    if explicit is not None:
        return explicit, []
    metadata = _metadata(facade_entry) if facade_entry is not None else {}
    density = _number(metadata.get("density_kg_m3"))
    width = _number(door.get("w"))
    height = _number(door.get("h"))
    thickness = _number(door.get("thickness"))
    if density is None:
        return None, ["density_kg_m3_facade"]
    if None in (width, height, thickness):
        return None, ["door_geometry"]
    volume_m3 = width * height * thickness / 1_000_000_000
    return volume_m3 * density, []


def evaluate_hinge_compatibility(
    door: Mapping[str, Any],
    hinge: Any,
    *,
    facade_entry: Any | None = None,
    hinge_count: int | None = None,
) -> dict[str, Any]:
    """Результат проверки одной створки с выбранной петлёй.

    `status`: `verified` — все характеристики подтверждены и совместимы;
    `unverified` — не хватает данных; `incompatible` — есть превышение
    или несовместимость.
    """
    metadata = _metadata(hinge)
    brand = _get(hinge, "brand", None) or metadata.get("manufacturer")
    max_mass = _number(metadata.get("max_door_mass_kg"))
    mount = _text(metadata.get("mount"))
    angle = _number(metadata.get("opening_angle_deg"))
    door_material_spec = _text(metadata.get("door_material"))
    reasons: list[str] = []
    missing: list[str] = []

    if not brand:
        missing.append("hinge_manufacturer")
    if max_mass is None:
        missing.append("hinge_max_door_mass_kg")
    if not mount:
        missing.append("hinge_mount_type")
    if angle is None:
        missing.append("hinge_opening_angle")
    if not door_material_spec:
        missing.append("hinge_door_material_spec")

    mass, mass_missing = door_mass_kg(door, facade_entry)
    missing.extend(mass_missing)
    door_mount = _text(
        door.get("hinge_mount")
        or (door.get("variant_material") or {}).get("mount")
    )
    if not door_mount:
        missing.append("door_opening_type")

    door_material = _text(
        (door.get("variant_material") or {}).get("name")
        if isinstance(door.get("variant_material"), dict)
        else door.get("material")
    )
    if door_material_spec and door_material:
        allowed = [part.strip() for part in door_material_spec.split(",") if part.strip()]
        if (
            "any" not in allowed
            and "люб" not in door_material_spec
            and not any(token in door_material for token in allowed)
        ):
            reasons.append("door_material_incompatible")
    elif door_material_spec and not door_material:
        missing.append("door_material")

    if mount and door_mount and mount != door_mount:
        reasons.append("opening_type_incompatible")

    required_hinges_by_mass = None
    if max_mass is not None and mass is not None:
        required_hinges_by_mass = max(1, math.ceil(mass / max_mass))
        if hinge_count is not None and hinge_count < required_hinges_by_mass:
            reasons.append("insufficient_hinges_for_door_mass")

    if reasons:
        status = "incompatible"
    elif missing:
        status = "unverified"
    else:
        status = "verified"
    return {
        "status": status,
        "reasons": list(dict.fromkeys(reasons)),
        "missing": list(dict.fromkeys(missing)),
        "door_height_mm": _number(door.get("h")),
        "door_mass_kg": round(mass, 3) if mass is not None else None,
        "hinge_article": _get(hinge, "article", None) or _get(hinge, "sku", None),
        "hinge_brand": brand,
        "max_door_mass_kg": max_mass,
        "opening_angle_deg": angle,
        "mount": mount or None,
        "hinge_count": hinge_count,
        "required_hinges_by_mass": required_hinges_by_mass,
    }
