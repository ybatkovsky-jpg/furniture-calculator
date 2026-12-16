"""Контур B: карточки приёмки, pending-манифест и диагностическая сборка."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
    load_detail_registry,
)
from app.services.bazis_real_kitchen_b import (
    assemble_diagnostic_contour_b,
    compare_b_with_a,
)
from app.services.bazis_real_kitchen_library_review import (
    acceptance_cards,
    library_candidates,
    pending_manifest,
    promote_modules,
)
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.pricing_policy import coerce_policy

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (ROOT / "data" / "furniture.db").is_file(),
    reason="рабочая БД не входит в CI",
)


def test_five_acceptance_cards_are_not_approved_without_technologist():
    cards = acceptance_cards()
    assert len(cards) == 5
    assert all(card["production_verified"] is False for card in cards)
    assert all(card["decision"]["approved"] is False for card in cards)
    assert all(card["technologist_checks"] for card in cards)
    assert all(card["source_sha256"] for card in cards if card["source_file"])


def test_library_candidates_and_pending_manifest_not_reviewed():
    candidates = library_candidates()
    assert candidates
    assert all(item["target_mm"] for item in candidates)
    manifest = pending_manifest(candidates)
    assert manifest["schema_version"] == 1
    assert manifest["modules"]
    assert all(
        row["status"] == "pending_review"
        and row["reviewed_by"] is None
        and row["measured_mm"] is None
        for row in manifest["modules"]
    )


def test_manifest_promotion_requires_real_technologist_and_measurements():
    candidates = library_candidates()
    manifest = pending_manifest(candidates)
    target = manifest["modules"][0]["id"]
    base = {
        "id": target,
        "reviewed_by": "Иванов И.И.",
        "evidence": "осмотр B3D и замер в БАЗИС",
        "measured_mm": {"width": 600, "height": 720, "depth": 550},
        "construction_id": "confirmed_lower_600",
    }
    for bad in (
        {**base, "reviewed_by": "технолог"},
        {**base, "reviewed_by": "pending"},
        {**base, "evidence": ""},
        {**base, "measured_mm": None},
        {**base, "construction_id": None},
    ):
        with pytest.raises(ValueError):
            promote_modules(manifest, [bad])
    promoted = promote_modules(manifest, [base])
    row = next(item for item in promoted["modules"] if item["id"] == target)
    assert row["status"] == "reviewed"
    assert row["reviewed_by"] == "Иванов И.И."
    # Исходный манифест не мутирован.
    original = next(item for item in manifest["modules"] if item["id"] == target)
    assert original["status"] == "pending_review"


def test_diagnostic_b_assembles_library_modules_without_generator(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("генератор не должен использоваться для B")

    monkeypatch.setattr(
        "app.services.bazis_real_kitchen.build_real_kitchen_tree", forbidden
    )
    catalog = load_project_catalog()
    row = assemble_diagnostic_contour_b(catalog, coerce_policy(None))
    assert row["contour"] == "B"
    assert row["status"] == "diagnostic_library"
    assert row["used_verified_library"] is True
    assert row["production_verified"] is False
    assert row["experimental_fallback"] is False
    assert row["panel_count"] == 72
    assert len(row["library_modules"]) == 5
    assert row["financial"]["purchase_known"] > 0
    assert row["client_price"]["status"] == "blocked"
    assert all(
        module["source_sha256"] for module in row["library_modules"]
    )


def test_b_a_comparison_reports_materials_sizes_counts_and_cost():
    catalog = load_project_catalog()
    identities = build_material_identities(catalog)
    a = estimate_contour_a(
        catalog, coerce_policy(None), matches=identities["matches"]
    )
    b = assemble_diagnostic_contour_b(catalog, coerce_policy(None))
    comparison = compare_b_with_a(b, load_detail_registry(), a)
    assert comparison["A"]["panels"] == 168
    assert comparison["B"]["panels"] == 72
    assert comparison["A"]["purchase_known"] > comparison["B"]["purchase_known"]
    assert comparison["dimensions"]["B_unmatched_units"] == 72
    assert comparison["cost"]["difference"] < 0
    assert "частичные" in comparison["cost"]["note"].lower()
