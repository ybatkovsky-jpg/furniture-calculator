"""Единая конструкция → снимок → смета → визуализация для трёх комплектаций."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from app.services.bazis_order_pipeline import (
    article_crosswalk,
    build_snapshot,
    estimate_from_snapshot,
    part_crosswalk,
    run_tier,
    verify_snapshot,
    write_snapshot,
)
from app.services.pricing_policy import coerce_policy
from tests.test_bazis_tier_estimate import catalog
from tests.test_bazis_variant_construction import tree


def _policy():
    return coerce_policy(None)


def _catalog():
    data = deepcopy(catalog())
    data["facades"] = [
        row for row in data["facades"] if row.get("id") != 10
    ]
    data["facades"].append({
        "id": 110,
        "name": "ФАСАДЫ ПВХ ЭФТРИ ПРОСТАЯ ФРЕЗЕРОВКА (Т,М) (I ГРУППА) 10/16 мм",
        "category": "ЭФТРИ ПВХ",
        "unit_price": 4751,
        "price_unit": "м²",
        "thickness_mm": 16,
        "sku": "PVC-16",
        "sheet_width_mm": None,
        "sheet_height_mm": None,
    })
    return data


def test_each_tier_uses_its_own_rebuilt_geometry():
    data = _catalog()
    base = build_snapshot(tree(), "base", catalog=data, policy=_policy(), job_id="t")
    standard = build_snapshot(
        tree(), "standard", catalog=data, policy=_policy(), job_id="t"
    )
    base_meta = base["construction"]["metadata"]["facade"]
    standard_meta = standard["construction"]["metadata"]["facade"]
    assert base_meta["thickness_mm"] == 16
    assert standard_meta["thickness_mm"] == 18
    assert base_meta["article"] != standard_meta["article"]

    def door(snapshot):
        return next(
            panel for panel in snapshot["spec"]["products"][0]["panels"]
            if panel.get("name") == "Дверь лв"
        )

    assert door(base)["thickness_mm"] == 16
    assert door(standard)["thickness_mm"] == 18
    base_geometry = base["visualization"]["geometry"]["panels"][0]
    standard_geometry = standard["visualization"]["geometry"]["panels"][0]
    assert base_geometry["material"]["article"] == base_meta["article"]
    assert standard_geometry["material"]["article"] == standard_meta["article"]
    assert base_geometry["thickness_mm"] != standard_geometry["thickness_mm"]


def test_snapshot_has_five_hashes_and_is_not_overwritten(tmp_path):
    snapshot = build_snapshot(
        tree(), "standard", catalog=_catalog(), policy=_policy(), job_id="t"
    )
    assert set(snapshot["hashes"]) == {
        "construction", "spec", "price", "policy", "visualization",
        "parameters",
    }
    assert all(len(value) == 64 for value in snapshot["hashes"].values())
    path = write_snapshot(snapshot, tmp_path)
    assert path.exists()
    with pytest.raises(FileExistsError):
        write_snapshot(snapshot, tmp_path)
    tampered = deepcopy(snapshot)
    tampered["spec"]["products"][0]["panels"][0]["material"] = "подмена"
    with pytest.raises(ValueError, match="изменён"):
        verify_snapshot(tampered)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tier", "comfort"),
        ("job_id", "другой-заказ"),
        ("selections", {}),
        ("hardware_counts", {"hinges": 99, "handles": 99}),
        ("schema_version", "bazis-order-snapshot-0.0"),
        ("production_verified", True),
    ],
)
def test_snapshot_protects_calculation_parameters(field, value):
    snapshot = build_snapshot(
        tree(), "standard", catalog=_catalog(), policy=_policy(), job_id="t"
    )
    tampered = deepcopy(snapshot)
    tampered[field] = value
    with pytest.raises(ValueError, match="изменён"):
        verify_snapshot(tampered)
    with pytest.raises(ValueError, match="изменён"):
        estimate_from_snapshot(tampered)


def test_estimate_from_snapshot_does_not_reselect_materials(monkeypatch):
    data = _catalog()
    snapshot = build_snapshot(
        tree(), "standard", catalog=data, policy=_policy(), job_id="t"
    )
    original = estimate_from_snapshot(snapshot)

    def forbidden(*args, **kwargs):
        raise AssertionError("после снимка материалы подбираться не должны")

    monkeypatch.setattr(
        "app.services.bazis_tier_estimate.select_tier", forbidden
    )
    monkeypatch.setattr(
        "app.services.bazis_order_pipeline.load_catalog", forbidden
    )
    again = estimate_from_snapshot(snapshot)
    assert again["financial"] == original["financial"]
    assert again["missing"] == original["missing"]
    # Изменение внешнего каталога после снимка не влияет на расчёт.
    data["ldsp"][1]["unit_price"] = 999_999
    third = estimate_from_snapshot(snapshot)
    assert third["financial"] == original["financial"]


def test_articles_match_between_cad_procurement_and_render_geometry():
    snapshot, estimate, crosswalk = run_tier(
        tree(), "standard", catalog=_catalog(), policy=_policy(), job_id="t"
    )
    assert crosswalk["fully_matched"] is True
    assert crosswalk["rows"]
    assert all(row["in_cad"] and row["in_procurement"] and row["in_render_geometry"]
               for row in crosswalk["rows"])
    assert article_crosswalk(snapshot, estimate) == crosswalk
    roles = {row["role"] for row in crosswalk["rows"]}
    assert {"facades", "ldsp", "edge", "hinges", "handles"} <= roles


def test_part_crosswalk_checks_identity_article_quantity_size_and_unit():
    snapshot, estimate, crosswalk = run_tier(
        tree(), "standard", catalog=_catalog(), policy=_policy(), job_id="t"
    )
    parts = crosswalk["parts"]
    assert parts["total"] == parts["matched"]
    assert parts["mismatched"] == 0
    panel = next(row for row in parts["rows"] if row["part_id"] == "model.1")
    assert panel["kind"] == "panel"
    assert panel["cad"]["article"] == panel["bom"]["article"]
    assert panel["cad"]["article"] == panel["procurement"]["article"]
    assert panel["cad"]["article"] == panel["visualization"]["article"]
    assert panel["cad"]["dimensions_mm"] == panel["bom"]["dimensions_mm"]
    assert panel["cad"]["dimensions_mm"] == panel["visualization"]["dimensions_mm"]
    assert panel["procurement"]["quantity_match"] is True
    assert panel["procurement"]["unit"] == "м²"

    bad_procurement = deepcopy(estimate)
    line = next(
        line for line in bad_procurement["procurement"]["lines"]
        if "model.1" in (line.get("source_refs") or [])
        and line.get("role") == "facades"
    )
    line["article"] = "WRONG"
    line["quantity"] = "999"
    line["unit"] = "шт"
    issues = " ".join(
        issue for row in part_crosswalk(snapshot, bad_procurement)["rows"]
        if row["part_id"] == "model.1" for issue in row["issues"]
    )
    assert "артикул" in issues
    assert "единица" in issues
    assert "количество" in issues

    bad_bom = deepcopy(snapshot)
    bad_bom["spec"]["products"][0]["panels"][0]["length_mm"] += 10
    bad_visual = deepcopy(snapshot)
    bad_visual["visualization"]["geometry"]["panels"][0]["material"]["article"] = "WRONG"
    first = bad_visual["visualization"]["geometry"]["panels"][0]["path"]
    bom_issues = " ".join(
        issue for row in part_crosswalk(bad_bom, estimate)["rows"]
        if row["part_id"] == first for issue in row["issues"]
    )
    visual_issues = " ".join(
        issue for row in part_crosswalk(bad_visual, estimate)["rows"]
        if row["part_id"] == first for issue in row["issues"]
    )
    assert "размеры" in bom_issues
    assert "артикул" in visual_issues


def test_both_scripts_use_one_pipeline():
    root = Path(__file__).resolve().parents[1]
    export = (root / "scripts" / "bazis_variant_export.py").read_text(encoding="utf-8")
    demo = (root / "scripts" / "bazis_kitchen_demo.py").read_text(encoding="utf-8")
    assert "prepare_kitchen_tree" in export and "run_tier" in export
    assert "prepare_kitchen_tree" in demo and "run_tier" in demo
    assert "tier_estimate(" not in demo
