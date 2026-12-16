"""Фактическая B, разделение A original/alternative и влияние ten needs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
    load_detail_registry,
)
from app.services.bazis_real_kitchen_b_actual import (
    connect_c_to_actual_b,
    features,
)
from app.services.bazis_real_kitchen_gap_review import build_gap_review
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.pricing_policy import coerce_policy

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "bazis" / "real_kitchen_02"
pytestmark = pytest.mark.skipif(
    not (ROOT / "data" / "furniture.db").is_file(),
    reason="рабочая БД не входит в CI",
)


def test_original_a_excludes_thickness_hardware_and_edge_substitutions():
    catalog = load_project_catalog()
    identities = build_material_identities(catalog)
    policy = coerce_policy(None)
    original = estimate_contour_a(
        catalog, policy, matches=identities["matches"], basis="original",
    )
    maximum = estimate_contour_a(
        catalog, policy, matches=identities["matches"],
    )
    assert original["basis"] == "original"
    assert original["financial"]["purchase_known"] == 23160.0
    assert maximum["financial"]["purchase_known"] == 77017.35
    assert original["financial_by_spec_basis"]["original_purchase_known"] == 23160.0
    assert original["financial_by_spec_basis"]["alternative_purchase_known"] == 0.0
    lines = original["procurement"]["lines"]
    assert not any(line.get("spec_basis") == "alternative_thickness" for line in lines)
    assert not any(line.get("spec_basis") == "alternative_substitution" for line in lines)
    assert not any(line.get("role") == "edge" for line in lines)
    by_basis = maximum["financial_by_spec_basis"]["purchase_by_basis"]
    assert by_basis["alternative_thickness"] == 20400.0
    assert by_basis["alternative_substitution"] == 27898.0
    assert by_basis["alternative_edge_rule"] == 5559.35


def test_ten_gaps_have_options_and_full_upper_bound_scenario():
    catalog = load_project_catalog()
    identities = build_material_identities(catalog)
    policy = coerce_policy(None)
    estimate = estimate_contour_a(
        catalog, policy, matches=identities["matches"],
    )
    review = build_gap_review(
        estimate, policy, load_detail_registry(),
    )
    assert len(review["rows"]) == 10
    assert all(row["checked_sources"] for row in review["rows"])
    assert all(row["options"] for row in review["rows"])
    assert review["summary"]["with_local_options"] == 10
    upper = review["upper_bound_scenario"]
    assert upper["purchase_delta_rub"] > 0
    assert upper["final_cash_delta_rub"] > upper["purchase_delta_rub"]
    assert estimate["financial"]["purchase_known"] + upper["purchase_delta_rub"] == 122347.02
    assert not any("production" in str(option).casefold()
                   for row in review["rows"] for option in row["options"])


def test_actual_b_manifest_and_comparison_are_not_production_verified():
    manifest = json.loads(
        (DOCS / "B_ACTUAL_MODULES_2026-12-15.json").read_text(encoding="utf-8")
    )
    comparison = json.loads(
        (DOCS / "B_ACTUAL_COMPARISON_2026-12-15.json").read_text(encoding="utf-8")
    )
    assembly = json.loads(
        (DOCS / "B_ACTUAL_ASSEMBLY_2026-12-15.json").read_text(encoding="utf-8")
    )
    assert len(manifest["modules"]) == 8
    assert {row["id"] for row in manifest["modules"]} == {
        "T1", "U1", "U2", "U3", "L1", "L2", "L3", "L4",
    }
    assert all(not row["production_verified"] for row in comparison["modules"])
    assert all(row["panel_count"] > 0 for row in manifest["modules"])
    assert comparison["summary"]["modules"] == 8
    assert comparison["summary"]["blocked"] == 7
    assert (DOCS / "b3d" / "REAL_KITCHEN_02_B_ACTUAL.b3d").is_file()
    assert assembly["production_verified"] is False
    assert assembly["total_objects"] > 100
    images = list((DOCS / "b_acceptance").glob("*.svg"))
    assert len(images) == 24
    assert all(image.stat().st_size > 500 for image in images)


def test_actual_b_detects_glass_shelves_drawers_tall_and_oven_gaps():
    comparison = json.loads(
        (DOCS / "B_ACTUAL_COMPARISON_2026-12-15.json").read_text(encoding="utf-8")
    )
    by_id = {row["id"]: row for row in comparison["modules"]}
    assert "glass_panels" in {
        item["code"] for item in by_id["U1"]["discrepancies"]
    }
    assert "aluminum_frames" in {
        item["code"] for item in by_id["U2"]["discrepancies"]
    }
    assert "fridge_roof" in {
        item["code"] for item in by_id["T1"]["discrepancies"]
    }
    assert "oven_niche" in {
        item["code"] for item in by_id["L2"]["discrepancies"]
    }
    assert "drawer_box_construction" in {
        item["code"] for item in by_id["L3"]["discrepancies"]
    }
    assert by_id["L3"]["actual"]["drawer_fronts"] == 4
    assert by_id["L1"]["actual"]["shelves"] == 1
    assert by_id["L4"]["discrepancies"]
    assert features([])["panels"] == 0


def test_c_requires_real_manager_confirmation_before_actual_b_selection():
    manifest = json.loads(
        (DOCS / "B_ACTUAL_MODULES_2026-12-15.json").read_text(encoding="utf-8")
    )
    comparison = json.loads(
        (DOCS / "B_ACTUAL_COMPARISON_2026-12-15.json").read_text(encoding="utf-8")
    )
    normalized = {
        "modules": [{
            "module_id": "rec-L1", "type": "lower_base",
            "width": 700, "height": 820, "depth": 560,
        }],
    }
    pending = connect_c_to_actual_b(normalized, manifest, comparison, {})
    assert pending["pipeline_status"] == "needs_manager_confirmation"
    row = pending["modules"][0]
    assert row["status"] == "needs_confirmation"
    assert row["candidates"][0]["id"] == "L1"
    assert row["production_verified"] is False

    fake = connect_c_to_actual_b(
        normalized, manifest, comparison,
        {"rec-L1": {"confirmed_by": "технолог", "real_module_id": "L1"}},
    )
    assert "nominal_reviewer_not_accepted" in fake["modules"][0]["blocking_reasons"]

    selected = connect_c_to_actual_b(
        normalized, manifest, comparison,
        {"rec-L1": {"confirmed_by": "Иванов И.И.", "real_module_id": "L1"}},
    )
    row = selected["modules"][0]
    assert row["status"] == "selected_but_not_production_verified"
    assert row["production_verified"] is False
    assert row["adapted_file"].endswith("L1_s1.b3d")
    assert selected["assembly_file"].endswith("REAL_KITCHEN_02_B_ACTUAL.b3d")
    assert selected["stages"]["detailing"] == "available_panel_manifest"
    assert selected["stages"]["financial_core"].startswith("available")
