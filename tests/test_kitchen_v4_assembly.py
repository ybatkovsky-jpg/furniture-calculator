"""Полная кухня версии 4: единый B3D, Blender и реальные артикулы."""

from __future__ import annotations

import hashlib
import json

from app.services.bazis_working_library import LIBRARY_DIR

KITCHEN = LIBRARY_DIR / "kitchen_v4"


def _manifest() -> dict:
    return json.loads(
        (KITCHEN / "KITCHEN_V4_ASSEMBLY_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )


def _geometry() -> dict:
    return json.loads(
        (KITCHEN / "KITCHEN_V4_BLENDER_GEOMETRY_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )


def test_single_b3d_contains_eight_named_modules_at_actual_positions():
    manifest = _manifest()
    b3d = KITCHEN / "REAL_KITCHEN_02_v4.b3d"
    assert b3d.is_file()
    assert hashlib.sha256(b3d.read_bytes()).hexdigest() == (
        manifest["b3d"]["sha256"]
    )
    assert manifest["total_panels"] == 107
    names = {item["name"] for item in manifest["modules"]}
    assert names == {f"KIT_{module}" for module in (
        "L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1"
    )}
    expected = {
        "T1": (0, 0), "U1": (700, 1500), "U2": (1800, 1500),
        "U3": (2700, 1500), "L1": (700, 0), "L2": (1400, 0),
        "L3": (2200, 0), "L4": (2800, 0),
    }
    by_name = {item["name"]: item for item in manifest["modules"]}
    for module, (x, y) in expected.items():
        bounds = by_name[f"KIT_{module}"]["bounds"]
        assert abs(bounds["min"][0] - x) <= 2.0, (module, bounds)
        assert abs(bounds["min"][1] - y) <= 2.0, (module, bounds)


def test_blender_scene_and_preview_exist():
    blend = KITCHEN / "REAL_KITCHEN_02_v4.blend"
    preview = KITCHEN / "REAL_KITCHEN_02_v4_preview.png"
    assert blend.is_file()
    assert blend.stat().st_size > 1_000_000
    assert blend.read_bytes()[:7] == b"BLENDER"
    assert preview.is_file()
    assert preview.stat().st_size > 20_000
    script = KITCHEN / "build_kitchen_v4_blender.py"
    assert script.is_file()
    assert "blender" in script.read_text(encoding="utf-8").lower()


def test_each_configuration_uses_real_commercial_articles():
    manifest = _manifest()
    tiers = manifest["tiers"]
    assert tiers["base"]["articles"]["ldsp"]["article"] == "CAT-00302"
    assert tiers["standard"]["articles"]["ldsp"]["article"] == "CAT-00303"
    assert tiers["comfort"]["articles"]["ldsp"]["article"] == "CAT-00001"
    assert tiers["base"]["articles"]["facades_18"]["article"] == "CAT-00306"
    assert tiers["standard"]["articles"]["facades_18"]["article"] == "CAT-00346"
    assert tiers["comfort"]["articles"]["facades_18"]["article"] == "CAT-00344"
    assert tiers["base"]["articles"]["hinges"]["article"] == "CAT-00109"
    assert tiers["standard"]["articles"]["hinges"]["article"] == "CAT-00112"
    assert tiers["comfort"]["articles"]["hinges"]["article"] == "CAT-00361"
    assert tiers["base"]["articles"]["drawers"]["article"] == "CAT-00429"
    assert tiers["base"]["articles"]["hdf"]["article"] == "CAT-00305"
    assert tiers["base"]["articles"]["glass"]["article"] == "CAT-00108"
    for tier in ("base", "standard", "comfort"):
        for role in ("ldsp", "facades_18", "facades_16", "hdf", "glass"):
            article = tiers[tier]["articles"][role]["article"]
            assert article and article.startswith("CAT-")
            assert article in tiers[tier]["all_articles"]


def test_blender_geometry_has_all_eight_modules_and_seven_roles():
    geometry = _geometry()
    assert len(geometry["modules"]) == 8
    assert sum(item["panel_count"] for item in geometry["modules"]) == 107
    roles = {
        panel["role"]
        for module in geometry["modules"]
        for panel in module["panels"]
    }
    assert {"ldsp", "facades_18", "facades_16", "hdf", "glass"} <= roles
