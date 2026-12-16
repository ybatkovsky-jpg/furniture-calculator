"""Proposal-only kitchen filling planner for pre-sale estimates.

Visible fronts are immutable inputs, not an inferred construction. Hidden
contents and hardware requirements are proposals, never production approvals.
No CAD, database, network, pricing or financial policy dependency.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from math import isfinite
from typing import Any

RULE_VERSION = "kitchen-filling-v0.1"
FRONT_KINDS = {
    "hinged", "lift", "drawer", "open", "appliance", "unknown", "panel",
}
MODULE_KINDS = {
    "lower_base", "drawer_base", "upper_base", "penal", "lower_sink",
    "lower_oven", "tall_fridge", "upper_glass", "open", "corner", "unknown",
}
TECHNICAL = {"lower_oven", "tall_fridge"}
DRAWER_PURPOSES = {
    "shallow": ("cutlery", "utensils", "small_accessories"),
    "deep": ("pots", "dry_goods", "large_utensils"),
    "unknown": ("general_storage",),
}
CABINET_PURPOSES = {
    "upper_base": ("dishes", "cups", "dry_goods"),
    "upper_glass": ("dishes", "cups", "dry_goods"),
    "lower_base": ("pots", "large_utensils", "dry_goods"),
    "drawer_base": ("general_storage",),
    "penal": ("dry_goods", "large_utensils", "seasonal_storage"),
    "corner": ("large_utensils", "pots", "dry_goods"),
    "open": ("display_storage",),
}

ROOM_DRAWER_PURPOSES = {
    "kitchen": DRAWER_PURPOSES,
    "wardrobe": {
        "shallow": ("socks", "accessories", "jewelry"),
        "deep": ("sweaters", "linen", "shoes"),
        "unknown": ("general_storage",),
    },
    "bathroom": {
        "shallow": ("cosmetics", "accessories", "medicine"),
        "deep": ("towels", "linen", "household"),
        "unknown": ("general_storage",),
    },
    "storage": {
        "shallow": ("stationery", "small_accessories", "tools"),
        "deep": ("documents", "archives", "household"),
        "unknown": ("general_storage",),
    },
}

ROOM_CABINET_PURPOSES = {
    "kitchen": CABINET_PURPOSES,
    "wardrobe": {
        "penal": ("hanging_long", "hanging_short", "shelves", "seasonal_storage"),
        "wardrobe": (
            "hanging_long", "hanging_short", "shelves", "seasonal_storage",
        ),
        "lower_base": ("shoes", "drawers", "household"),
        "upper_base": ("seasonal_storage", "shelves"),
        "open": ("display_storage", "shelves"),
    },
    "bathroom": {
        "lower_base": ("towels", "cosmetics", "household"),
        "upper_base": ("cosmetics", "towels", "medicine"),
        "penal": ("towels", "linen", "cosmetics"),
        "open": ("cosmetics", "towels"),
    },
    "storage": {
        "penal": ("documents", "archives", "shelves", "household"),
        "lower_base": ("household", "bulky", "documents"),
        "upper_base": ("display_storage", "documents", "cups"),
        "open": ("display_storage", "shelves"),
    },
}


def _positive(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) and number > 0 else None


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _hinges(front: dict, policy: dict | None) -> dict:
    """Количество петель по правилу компании или явному конверту нагрузки."""
    requirement = {
        "kind": "hinge", "soft_close_required": True, "quantity": None,
        "unit": "piece", "status": "needs_selection",
    }
    if policy:
        bands = policy.get("height_bands")
        height = _positive(front.get("height_mm"))
        if bands and height is not None:
            for band in bands:
                if not isinstance(band, dict):
                    continue
                max_height = _positive(band.get("max_height_mm"))
                if max_height is None or height <= max_height:
                    requirement.update(
                        quantity=int(band.get("quantity") or 0) or None,
                        system_id=policy.get("system_id"),
                        source=policy.get("source"),
                        status="proposed",
                        soft_close_required=bool(
                            policy.get("soft_close", True)
                        ),
                        manufacturer_confirmation_required=bool(
                            policy.get("requires_manufacturer_confirmation")
                        ),
                    )
                    break
            return requirement
        limits = [_positive(policy.get(key)) for key in
                  ("max_height_mm", "max_width_mm", "max_mass_kg")]
        actual = [_positive(front.get(key)) for key in
                  ("height_mm", "width_mm", "mass_kg")]
        if (
            policy.get("source") and policy.get("system_id")
            and policy.get("soft_close") is True
            and all(value is not None for value in limits + actual)
            and all(a <= b for a, b in zip(actual, limits))
        ):
            requirement.update(
                quantity=2, system_id=policy["system_id"],
                source=policy["source"], status="proposed",
            )
    return requirement


def _hardware(front: dict, policy: dict | None) -> list[dict]:
    kind = front["kind"]
    if kind == "hinged":
        return [_hinges(front, policy)]
    if kind == "lift":
        gaslift = front.get("lift_system") == "gaslift"
        return [{
            "kind": "lift_system", "quantity": None, "unit": "set",
            "system_hint": "gaslift" if gaslift else None,
            "soft_close_required": not gaslift,
            "separate_hinges_soft_close_required": not gaslift,
            "status": "needs_selection",
            "note": "Check mechanism/hinge compatibility and load; no assumed kit count.",
        }]
    if kind == "drawer":
        return [{
            "kind": "drawer_system", "quantity": 1, "unit": "set",
            "soft_close_required": True, "status": "needs_selection",
            "note": "Select compatible complete system; no component double-counting.",
        }]
    return []


def propose_kitchen_filling(
    modules: list[dict],
    *,
    hinge_policy: dict | None = None,
    shelf_defaults: dict[str, int] | None = None,
    company_rules: dict | None = None,
    room_type: str = "kitchen",
) -> dict:
    """Create a deterministic proposal; one call represents ONE kitchen.

    Input: explicit module IDs/kinds, dimensions (nullable), ordered visible
    fronts with IDs/kinds. Drawer storage_class (shallow/deep/unknown) is a
    user or rule-derived parameter, not inferred from a decorative front.
    Optional purpose is a user override. Optional zone is a layout hint.
    Shelf defaults must be provided by the caller from company rules.
    Missing/unknown information stays unresolved. No price or release flag
    can be authorized by this function.
    """
    if not isinstance(modules, list) or not modules:
        raise ValueError("modules must be a non-empty list")
    if room_type not in ROOM_DRAWER_PURPOSES:
        raise ValueError(f"unsupported room_type: {room_type}")
    drawer_purposes = ROOM_DRAWER_PURPOSES[room_type]
    cabinet_purposes = ROOM_CABINET_PURPOSES[room_type]
    if company_rules is None:
        try:
            from app.services.sales_rules import company_filling_defaults

            company_rules = company_filling_defaults()
        except (ImportError, OSError, ValueError):
            company_rules = {}
    if hinge_policy is None:
        hinge_policy = company_rules.get("hinge_policy")
    if shelf_defaults is None:
        shelf_defaults = company_rules.get("shelf_defaults") or {}
    shelf_defaults = shelf_defaults or {}
    for kind, count in shelf_defaults.items():
        if kind not in MODULE_KINDS or type(count) is not int or count < 0:
            raise ValueError("invalid shelf default")
    rows = deepcopy(modules)
    module_ids: set[str] = set()
    front_ids: set[str] = set()
    blockers: list[dict] = []
    used: Counter[str] = Counter()
    drawers: list[tuple[dict, dict]] = []
    cabinet_candidates: list[dict] = []

    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("each module must be an object")
        mid = _identifier(row.get("id"), "module id")
        row["id"] = mid
        if mid in module_ids:
            raise ValueError(f"duplicate module: {mid}")
        module_ids.add(mid)
        kind = row.get("kind")
        if kind not in MODULE_KINDS:
            raise ValueError(f"unsupported module kind: {kind}")
        if kind == "unknown":
            blockers.append({"module": mid, "field": "kind"})
        for key in ("width_mm", "height_mm", "depth_mm"):
            if _positive(row.get(key)) is None:
                blockers.append({"module": mid, "field": key})
        if not isinstance(row.get("fronts"), list):
            raise TypeError(f"{mid}: explicit fronts list required")
        proposal = {"status": "proposed", "shelves": None, "purpose": None}
        row["filling_proposal"] = proposal
        purpose = row.get("purpose")
        if purpose:
            proposal["purpose"] = _identifier(purpose, "module purpose")
            proposal["purpose_source"] = "input_override"
            used[purpose] += 1
        if kind in TECHNICAL or kind == "lower_sink":
            proposal["purpose"] = purpose or (
                "appliance_space" if kind in TECHNICAL else "sink_services"
            )
            proposal["note"] = "No automatic storage or shelves in service space."
        for front in row["fronts"]:
            if not isinstance(front, dict):
                raise TypeError(f"{mid}: each front must be an object")
            fid = _identifier(front.get("id"), "front id")
            front["id"] = fid
            if fid in front_ids:
                raise ValueError(f"duplicate front: {fid}")
            front_ids.add(fid)
            if front.get("kind") not in FRONT_KINDS:
                raise ValueError(f"{fid}: invalid front kind")
            if front["kind"] == "unknown":
                blockers.append({"front": fid, "field": "kind"})
            if front["kind"] in {"hinged", "lift", "drawer"}:
                for key in ("width_mm", "height_mm"):
                    if _positive(front.get(key)) is None:
                        blockers.append({"front": fid, "field": key})
            front["hardware_requirements"] = _hardware(front, hinge_policy)
            if any(r["status"] == "needs_selection" for r in front["hardware_requirements"]):
                blockers.append({"front": fid, "field": "hardware_selection"})
            if front["kind"] == "drawer":
                if front.get("purpose"):
                    explicit = _identifier(front["purpose"], "drawer purpose")
                    used[explicit] += 1
                    front["purpose_proposal"] = explicit
                    front["purpose_source"] = "input_override"
                elif kind in TECHNICAL or kind == "lower_sink":
                    blockers.append({"front": fid, "field": "service_clearance"})
                else:
                    drawers.append((row, front))
        storage_fronts = any(
            f["kind"] in {"hinged", "lift", "open"} for f in row["fronts"]
        ) or kind == "open"
        if storage_fronts and kind not in TECHNICAL and kind != "lower_sink":
            if type(row.get("shelves")) is int and row["shelves"] >= 0:
                proposal["shelves"] = row["shelves"]
                proposal["shelf_source"] = "input_override"
            elif kind in shelf_defaults and not any(
                f["kind"] == "drawer" for f in row["fronts"]
            ):
                proposal["shelves"] = shelf_defaults[kind]
                proposal["shelf_source"] = "caller_company_default"
            else:
                blockers.append({"module": mid, "field": "shelves"})
            if not purpose:
                cabinet_candidates.append(row)
        elif (
            storage_fronts
            and kind == "lower_sink"
            and type(row.get("shelves")) is int
            and row["shelves"] >= 0
        ):
            # Явно заданная полка в мойке — факт проекта, а не авто-догадка:
            # служба мойки сама по себе полки не получает (см. тест).
            proposal["shelves"] = row["shelves"]
            proposal["shelf_source"] = "input_override"

    # Stable, whole-kitchen allocation. A second shallow drawer is not
    # automatically a second cutlery organizer. Deep drawers remain distinct.
    drawers.sort(key=lambda pair: (
        0 if (pair[1].get("storage_class") == "shallow" and
              pair[0].get("zone") == "prep") or (
              pair[1].get("storage_class") == "deep" and
              pair[0].get("zone") == "cooking") else 1,
        pair[0]["id"], pair[1]["id"],
    ))
    for row, front in drawers:
        storage_class = front.get("storage_class") or "unknown"
        if storage_class not in drawer_purposes:
            raise ValueError("invalid drawer storage_class")
        choices = drawer_purposes[storage_class]
        if storage_class == "deep" and row.get("zone") != "cooking":
            choices = ("dry_goods", "pots", "large_utensils")
        purpose = next((p for p in choices if not used[p]), "general_storage")
        used[purpose] += 1
        front["purpose_proposal"] = purpose
        front["purpose_source"] = RULE_VERSION
        if storage_class == "unknown":
            blockers.append({"front": front["id"], "field": "storage_class"})

    for row in sorted(cabinet_candidates, key=lambda value: value["id"]):
        choices = cabinet_purposes.get(row["kind"], ("general_storage",))
        purpose = next((p for p in choices if not used[p]), "general_storage")
        used[purpose] += 1
        row["filling_proposal"].update(
            purpose=purpose, purpose_source=RULE_VERSION,
        )

    return {
        "rule_version": RULE_VERSION,
        "company_rules_version": (
            company_rules.get("rules_version")
            if isinstance(company_rules, dict) else None
        ),
        "scope": "one_kitchen",
        "status": "proposal_only",
        "modules": rows,
        "visible_front_count": len(front_ids),
        "purpose_counts": dict(sorted(used.items())),
        "unresolved": blockers,
        "requires_manager_confirmation": True,
        "client_price_allowed": False,
        "production_ready": False,
    }
