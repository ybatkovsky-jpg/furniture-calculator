"""Поэлементная сверка 168 деталей и перечень недостающих данных."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from app.services.bazis_real_kitchen import SOURCE_HARDWARE
from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
    load_detail_registry,
    load_source_hardware,
)
from app.services.bazis_real_kitchen_missing import (
    build_missing_rows,
    render_markdown,
)
from app.services.bazis_real_kitchen_reconciliation import build_reconciliation
from app.services.pricing_policy import coerce_policy

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "bazis" / "real_kitchen_02"


def test_reconciliation_explains_every_source_and_reconstruction_panel():
    data = build_reconciliation()
    summary = data["summary"]
    assert summary == {
        "source_units": 168,
        "reconstruction_panels": 90,
        "matched_units": 18,
        "source_unmatched_units": 150,
        "reconstruction_unmatched_panels": 72,
        "source_statuses": {
            "matched_geometry_material_diff": 18,
            "missing_in_reconstruction": 101,
            "outside_reconstruction_scope": 45,
            "reconstruction_quantity_shortfall": 4,
        },
        "reconstruction_statuses": {
            "added_by_reconstruction": 72,
            "matched_geometry_material_diff": 18,
        },
        "all_explained": True,
    }
    assert len({row["unit_id"] for row in data["source"]}) == 168
    assert len({row["panel_id"] for row in data["reconstruction"]}) == 90
    assert all(row["explanation"] for row in data["source"])
    assert all(row["explanation"] for row in data["reconstruction"])
    # Даже совпавшие по размеру детали не скрывают разницу материалов.
    matched = [
        row for row in data["source"]
        if row["status"] == "matched_geometry_material_diff"
    ]
    assert matched and all("материал" in row["explanation"] for row in matched)
    assert all(
        row["matched_source_unit_id"] is None
        for row in data["reconstruction"]
        if row["status"] == "added_by_reconstruction"
    )


def test_committed_reconciliation_artifacts_match_168_units():
    data = json.loads((DOCS / "reconciliation_168.json").read_text(encoding="utf-8"))
    assert data["summary"]["source_units"] == 168
    assert len(data["source"]) == 168
    with (DOCS / "reconciliation_168.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 168
    assert all(row["explanation"] for row in rows)
    recon = json.loads(
        (DOCS / "reconciliation_168.json").read_text(encoding="utf-8")
    )["reconstruction"]
    assert len(recon) == 90


def test_missing_data_is_short_actionable_table_without_invented_prices():
    registry = load_detail_registry()
    hardware = load_source_hardware()
    estimate = estimate_contour_a(
        {"ldsp": [], "facades": [], "hdf": [], "hinges": [],
         "drawers": [], "handles": [], "accessories": []},
        coerce_policy(None),
        registry=registry,
    )
    offer = [
        row for row in SOURCE_HARDWARE
        if str(row.get("source")) not in {"elements.txt"}
    ]
    rows = build_missing_rows(
        registry, hardware, estimate, offer_hardware=offer
    )
    assert rows
    assert len(rows) <= 30
    assert any("Kronospan" in row["item"] for row in rows)
    assert any("NCS" in row["item"] for row in rows)
    assert any("Кромка" in row["item"] for row in rows)
    assert any("Стоевая" in row["item"] for row in rows)
    assert any("Ящик FIRMAX" in row["item"] for row in rows)
    assert all(row["who"] for row in rows)
    assert all(row["missing"] for row in rows)
    markdown = render_markdown(rows, registry=registry)
    assert "| № | Что заполнить |" in markdown
    assert "Цена/ед." in markdown
    assert "446200" not in markdown
    assert "историческая стоимость не использовалась" in markdown.lower()

    committed = json.loads(
        (DOCS / "MISSING_DATA_2026-12-15.json").read_text(encoding="utf-8")
    )
    assert committed["project"] == "REAL-KITCHEN-02"
    assert committed["contour"] == "A"
    assert committed["source_registry"]["units"] == 168
    assert committed["rows"]
