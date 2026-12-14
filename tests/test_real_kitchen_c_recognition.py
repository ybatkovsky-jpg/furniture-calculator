"""Контур C REAL-KITCHEN-02: распознавание → модули → деталировка → смета."""

from __future__ import annotations

from app.services.bazis_real_kitchen_c import (
    estimate_contour_c,
    load_recognition,
    normalize_modules,
    selections_for_c,
)
from app.services.pricing_policy import coerce_policy
from tests.test_bazis_tier_estimate import catalog


def test_c_reads_recognition_and_keeps_modules():
    recognition = load_recognition()
    normalized = normalize_modules(recognition)
    assert len(recognition["modules"]) == 5
    assert len(normalized["modules"]) == 5
    assert all(
        module["width"] > 0 and module["height"] > 0 and module["depth"] > 0
        for module in normalized["modules"]
    )
    assert normalized["critical"] is True
    assert normalized["needs_confirmation"] is True
    assert normalized["quality_flags"]


def test_c_excludes_non_cabinet_and_invalid_modules():
    recognition = {
        "modules": [
            {
                "type": "lower_base", "width": 600, "height": 820,
                "depth": 560, "facades": {"count": 2},
            },
            {
                "type": "fridge", "width": 600, "height": 1800,
                "depth": 600,
            },
            {
                "type": "countertop", "width": 1800, "height": 38,
                "depth": 600,
            },
            {
                "type": "upper_base", "width": 600, "height": 0,
                "depth": 350,
            },
        ],
        "meta": {},
    }
    normalized = normalize_modules(recognition)
    assert len(normalized["modules"]) == 1
    assert normalized["modules"][0]["type"] == "lower_base"
    reasons = {row["reason"] for row in normalized["excluded"]}
    assert reasons == {"non_cabinet_element", "missing_or_invalid_dimensions"}


def test_c_selections_come_from_checked_tier_rules():
    selected = selections_for_c(catalog(), "standard")
    assert selected["materials"]["ldsp"]["name"] == "LAMARTY однотон"
    assert selected["materials"]["facades"]["price_unit"] == "м²"
    assert selected["hardware"]["hinges"]["price"] > 0
    assert selected["selections"]["ldsp"].compatibility in ("verified", "assumed")


def test_c_builds_detailing_and_blocks_unconfirmed_client_price():
    row = estimate_contour_c(
        catalog(), coerce_policy(None), recognition=load_recognition()
    )
    assert row["contour"] == "C"
    assert row["status"] == "preliminary"
    assert len(row["modules"]) == 5
    assert row["detailing"]["parts_total"] > 0
    assert row["detailing"]["lines_total"] > 0
    assert row["financial"]["final_cash"] > 0
    assert row["financial"]["final_noncash"] > row["financial"]["final_cash"]
    assert row["client_price"]["status"] == "blocked"
    assert row["client_price"]["amount_cash"] is None
    assert any("распознавание" in reason for reason in row["blocking_reasons"])
    assert any("требуют подтверждения" in reason for reason in row["blocking_reasons"])
    # Неизвестные цены не превращаются в ноль молча.
    assert row["missing_prices"]


def test_c_has_no_generator_dependency():
    from pathlib import Path
    source = Path(
        "app/services/bazis_real_kitchen_c.py"
    ).read_text(encoding="utf-8")
    assert "build_real_kitchen_tree" not in source
    assert "estimate_contour_a" not in source
    assert "estimate_contour_b" not in source
