"""Альтернативные цены не попадают в подтверждённую закупку."""

from __future__ import annotations

import json
import pytest

from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    combined_library_spec,
    library_alternative_matches,
    library_catalog_with_alternatives,
    library_price_matches,
)
from app.services.pricing_policy import load_policy_from_sqlite
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (ROOT / "data" / "furniture.db").is_file(),
    reason="рабочая БД не входит в CI",
)


def test_alternative_order_classifies_alternative_lines_separately():
    raw = json.loads(
        (LIBRARY_DIR / "raw" / "final_all_modules.json").read_text(
            encoding="utf-8"
        )
    )
    trees = raw["items"]
    catalog = load_project_catalog()
    policy = load_policy_from_sqlite(
        Path(__file__).resolve().parents[1] / "data" / "furniture.db"
    )
    confirmed = combined_library_spec(
        trees, catalog, policy, tier_key="base",
        matches=library_price_matches("base"),
        job_id="test-alternative-confirmed",
    )
    alternative_catalog = library_catalog_with_alternatives(catalog)
    alternative_ids = {
        int(item["id"]) for item in alternative_catalog["alternative"]
    }
    alternative = combined_library_spec(
        trees,
        alternative_catalog,
        policy,
        tier_key="base",
        matches=(
            library_price_matches("base") + library_alternative_matches()
        ),
        job_id="test-alternative-order",
    )
    lines = alternative["procurement"]["lines"]
    alt_lines = [
        line for line in lines
        if int(line["price_item_id"]) in alternative_ids
    ]
    assert alt_lines
    assert all(line["alternative_price"] is True for line in alt_lines)
    assert all(line["cost_class"] == "alternative" for line in alt_lines)
    assert all(
        line["cost_class"] != "confirmed"
        for line in lines
        if int(line["price_item_id"]) in alternative_ids
    )
    confirmed_lines = [
        line for line in lines
        if line["cost_class"] == "confirmed"
        and int(line["price_item_id"]) in alternative_ids
    ]
    assert confirmed_lines == []

    # Подтверждённая часть не выросла от альтернативных позиций.
    assert alternative["financial"]["purchase_confirmed"] == (
        confirmed["financial"]["purchase_confirmed"]
    )
    assert alternative["financial"]["purchase_alternative"] > 0
    assert alternative["financial"]["purchase_known"] == pytest.approx(
        confirmed["financial"]["purchase_known"]
        + alternative["financial"]["purchase_alternative"],
        abs=0.01,
    )
    assert alternative["complete"] is False
    assert alternative["client_price"]["status"] == "blocked"
    assert any(
        line["price_item_id"] in alternative_ids
        for line in alternative["procurement"]["lines"]
    )


def test_alternative_configuration_artifact_has_no_alt_in_confirmed():
    order = json.loads(
        (LIBRARY_DIR / "ORDER_BASE_ALTERNATIVE_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )
    financial = order["financial"]
    assert "purchase_alternative" in financial
    assert financial["purchase_alternative"] > 0
    alt_lines = [
        line for line in order["procurement"]["lines"]
        if line.get("alternative_price")
    ]
    assert alt_lines
    assert all(line["cost_class"] == "alternative" for line in alt_lines)
    assert financial["purchase_confirmed"] == float(
        order["procurement"]["confirmed_purchase_cost_rub"]
    )
    assert financial["purchase_known"] == float(
        order["procurement"]["known_purchase_cost_rub"]
    )
