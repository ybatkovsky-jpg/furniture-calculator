"""Показатели совместимости петель и ящиков."""

from __future__ import annotations

import json

from app.services.bazis_hardware_compat import (
    door_mass_kg,
    evaluate_hinge_compatibility,
)


def _hinge(**meta):
    return {
        "brand": "BOYARD",
        "article": "H-1",
        "metadata_json": json.dumps(meta, ensure_ascii=False),
    }


def _door(**changes):
    row = {
        "w": 600,
        "h": 700,
        "thickness": 16,
        "hinge_mount": "overlay",
        "variant_material": {"name": "ФАСАДЫ ПВХ ЭФТРИ ПРОСТАЯ ФРЕЗЕРОВКА"},
    }
    row.update(changes)
    return row


def _facade():
    return {"metadata_json": json.dumps({"density_kg_m3": 800})}


def test_hinge_is_checked_by_mass_material_mount_and_manufacturer():
    hinge = _hinge(
        max_door_mass_kg=6,
        mount="overlay",
        opening_angle_deg=110,
        door_material="пвх",
    )
    result = evaluate_hinge_compatibility(
        _door(), hinge, facade_entry=_facade(), hinge_count=2
    )
    assert result["status"] == "verified"
    assert result["door_mass_kg"] == 5.376
    assert result["max_door_mass_kg"] == 6
    assert result["reasons"] == [] and result["missing"] == []


def test_missing_manufacturer_spec_is_not_assumed_compatible():
    result = evaluate_hinge_compatibility(
        _door(), _hinge(), facade_entry=_facade(), hinge_count=2
    )
    assert result["status"] == "unverified"
    assert "hinge_max_door_mass_kg" in result["missing"]
    assert "hinge_door_material_spec" in result["missing"]


def test_hinge_count_is_checked_against_door_mass_not_only_height():
    hinge = _hinge(
        max_door_mass_kg=2,
        mount="overlay",
        opening_angle_deg=110,
        door_material="пвх",
    )
    result = evaluate_hinge_compatibility(
        _door(), hinge, facade_entry=_facade(), hinge_count=2
    )
    assert result["status"] == "incompatible"
    assert result["required_hinges_by_mass"] == 3
    assert "insufficient_hinges_for_door_mass" in result["reasons"]


def test_wrong_opening_type_and_material_are_rejected():
    hinge = _hinge(
        max_door_mass_kg=20,
        mount="inset",
        opening_angle_deg=110,
        door_material="алюминий",
    )
    result = evaluate_hinge_compatibility(
        _door(), hinge, facade_entry=_facade(), hinge_count=2
    )
    assert result["status"] == "incompatible"
    assert "opening_type_incompatible" in result["reasons"]
    assert "door_material_incompatible" in result["reasons"]


def test_door_mass_requires_explicit_density_not_typical_constant():
    mass, missing = door_mass_kg(_door(), {"metadata_json": "{}"})
    assert mass is None
    assert missing == ["density_kg_m3_facade"]
