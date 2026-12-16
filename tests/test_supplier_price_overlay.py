"""Подтверждённые цены поставщика закрывают missing без правки БД."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.bazis_auto_pipeline import detailing_from_b3d_trees
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_supplier_prices import (
    catalog_with_supplier_prices,
    confirmed_overlay_from_rows,
)
from app.services.bazis_working_library import library_price_matches
from app.services.pricing_policy import load_policy_from_sqlite

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (ROOT / "data" / "furniture.db").is_file(),
    reason="рабочая БД не входит в CI",
)


def test_confirmed_supplier_overlay_closes_missing_but_keeps_client_gate():
    request = json.loads(
        Path(
            "docs/bazis/working_library"
            "/SUPPLIER_PRICE_REQUEST_2026-12-16.json"
        ).read_text(encoding="utf-8")
    )
    rows = []
    for row in request["rows"]:
        rows.append({
            **row,
            "supplier_article": "SUP-" + row["article"].replace("ALT-", ""),
            "supplier_unit_price": row["reference_unit_price"],
            "supplier_invoice": "TEST-INVOICE-1",
        })
    overlay = confirmed_overlay_from_rows(rows, require_complete=True)
    assert len(overlay["items"]) == 9
    assert not overlay["rejected"]
    assert all(
        not item["article"].startswith("ALT-")
        for item in overlay["items"]
    )
    folder = Path("docs/bazis/working_library/orders/REAL-03")
    plan = json.loads(
        (folder / "REAL-03_PLAN.json").read_text(encoding="utf-8")
    )
    trees = json.loads(
        (folder / "REAL-03_TREE.json").read_text(encoding="utf-8")
    )
    catalog = catalog_with_supplier_prices(
        load_project_catalog(), overlay
    )
    estimate = detailing_from_b3d_trees(
        plan, trees,
        price_catalog=catalog,
        policy=load_policy_from_sqlite(Path("data/furniture.db")),
        tier_key="base",
        matches=library_price_matches("base") + overlay["matches"],
    )
    assert estimate["procurement"]["missing"] == []
    assert estimate["procurement"]["complete"] is True
    assert estimate["financial"]["purchase_alternative"] == 0.0
    assert estimate["financial"]["purchase_confirmed"] > 0
    # Выпуск КП остаётся закрытым существующим fail-closed мостом;
    # финансовую политику тест не обходит.
    assert estimate["client_price"]["available"] is False
    assert estimate["client_price"]["blocking_reasons"]
