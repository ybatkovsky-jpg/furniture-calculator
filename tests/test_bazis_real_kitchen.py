"""REAL-KITCHEN-02: компоновка, деталировка, геометрия и честная смета."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from app.services.bazis_blender_geometry import (
    build_blender_geometry,
    validate_geometry_against_tree,
)
from app.services.bazis_real_kitchen import (
    MODULES,
    build_real_kitchen_context_tree,
    build_real_kitchen_tree,
    estimate_real_kitchen,
    project_catalog,
    project_selections,
    real_kitchen_spec,
)
from app.services.pricing_policy import coerce_policy
from tests.test_bazis_tier_estimate import catalog


def _catalog():
    data = deepcopy(catalog())
    data["ldsp"].append({
        "id": 302,
        "name": "LAMARTY однотон",
        "category": "ЛДСП",
        "unit_price": 5100,
        "price_unit": "лист",
        "thickness_mm": None,
        "sheet_width_mm": 2800,
        "sheet_height_mm": 2070,
        "sku": "LAM",
        "internal_id": "CAT-00302",
    })
    return data


def test_reconstruction_composition_uses_confirmed_and_documented_modules():
    assert len(MODULES) == 8
    by_key = {module.key: module for module in MODULES}
    # Подтверждённые менеджером размеры сохранены.
    assert (by_key["U1"].width_mm, by_key["U1"].height_mm, by_key["U1"].depth_mm) == (
        700, 720, 350
    )
    assert (by_key["U2"].width_mm, by_key["U2"].height_mm, by_key["U2"].depth_mm) == (
        900, 720, 350
    )
    assert (by_key["L1"].width_mm, by_key["L1"].height_mm, by_key["L1"].depth_mm) == (
        700, 820, 560
    )
    assert (by_key["L2"].width_mm, by_key["L2"].height_mm, by_key["L2"].depth_mm) == (
        800, 820, 560
    )
    # L3 уточнена по коробам Tandem 526 мм, а не по ошибочным 800.
    assert by_key["L3"].width_mm == 600
    assert by_key["L4"].width_mm == 1000
    assert max(module.x_mm + module.width_mm for module in MODULES) == 3800


def test_real_panels_are_16mm_body_and_19mm_facades():
    spec = real_kitchen_spec()
    panels = spec.products[0]["panels"]
    facades = [panel for panel in panels
               if "Фасад" in str(panel.get("material"))]
    assert facades
    assert all(panel["thickness_mm"] == 19 for panel in facades)
    body = [panel for panel in panels
            if str(panel.get("material")).startswith("ЛДСП")]
    assert body and all(panel["thickness_mm"] == 16 for panel in body)
    # 18-мм прайсовая EVOGLOSS не подставляется в 19-мм геометрию.
    assert all("18" not in str(panel.get("material")) for panel in facades)


def test_hardware_matches_source_structure():
    spec = real_kitchen_spec()
    rows = {row["name"]: row["quantity"]
            for row in spec.products[0]["extra_materials"]}
    assert rows["Петля FIRMAX накладная с доводчиком"] == 15
    assert rows["Петля FIRMAX накладная d=35 с доводчиком"] == 12
    assert rows["ножка кухонная"] == 24
    assert rows["Ящик FIRMAX с тонкой металлической боковиной"] == 4
    assert sum(v for k, v in rows.items() if "Петля FIRMAX" in k) == 27


def test_geometry_is_valid_and_context_is_explicitly_marked():
    tree = build_real_kitchen_tree()
    spec = real_kitchen_spec()
    context_tree = build_real_kitchen_context_tree()
    billable = build_blender_geometry(tree, priced_spec=spec)
    context = build_blender_geometry(context_tree)
    assert validate_geometry_against_tree(billable, tree) == []
    assert validate_geometry_against_tree(context, context_tree) == []
    assert len(billable["panels"]) == 90
    assert len(context["panels"]) == 8
    assert all(panel["decorative_context"] for panel in context["panels"])
    assert all(not panel["decorative_context"] for panel in billable["panels"])
    body = [panel for panel in billable["panels"]
            if (panel.get("material") or {}).get("article") is None
            and (panel.get("material") or {}).get("decor_code") == "LAMARTY white"]
    assert body
    facade = [panel for panel in billable["panels"]
              if "EVOGLOSS" in str((panel.get("material") or {}).get("price_material"))]
    assert facade
    assert all(
        (panel["material"] or {}).get("decor_code") == "P101 Bianco"
        and (panel["material"] or {}).get("article") is None
        for panel in facade
    )


def test_real_project_cost_is_blocked_not_fitted_to_history():
    row = estimate_real_kitchen(_catalog(), coerce_policy(None))
    assert row["tier"] == "real"
    assert row["client_price"]["status"] == "blocked"
    assert row["client_price"]["amount_cash"] is None
    assert row["complete"] is False
    # EVOGLOSS 18 мм не получил цену 19-мм фасада.
    assert not any(
        line.get("role") == "facades"
        for line in row["procurement"]["lines"]
    )
    assert any(
        item.get("reason") == "no_compatible_tier_material"
        and "EVOGLOSS" in str(item.get("source"))
        for item in row["missing"]
    )
    # В текущем прайсе нет FIRMAX, LAMARTY-кромки и HDF — они в missing.
    assert any("FIRMAX" in str(item.get("source")) for item in row["missing"])
    assert any("LAMARTY" in str(item.get("source")) for item in row["missing"])


def test_source_inventory_is_anonymized_and_keeps_counts():
    path = (
        Path(__file__).resolve().parents[1] / "docs" / "bazis"
        / "real_kitchen_02" / "source_inventory.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["project"] == "REAL-KITCHEN-02"
    assert data["details"]["furniture_units"] == 168
    assert data["details"]["body_ge16_units"] == 122
    assert data["details"]["by_thickness_mm"]["16"]["units"] == 97
    assert data["hardware"]["positions"] == 13
    assert "Истомина" not in path.read_text(encoding="utf-8")


def test_project_catalog_never_forces_price_item_characteristics():
    data = _catalog()
    before = deepcopy(data)
    resolved = project_catalog(data, confirmed_articles=("CAT-00302",))
    row = next(item for item in resolved["ldsp"] if item["id"] == 302)
    # Толщину позиции прайса не дописываем даже при подтверждённом артикуле.
    assert row["thickness_mm"] is None
    assert row["project_evidence"]
    assert data == before


def test_project_selection_requires_confirmed_article_and_matching_thickness():
    data = _catalog()
    unconfirmed = project_selections(data)
    assert unconfirmed["ldsp"].entry is None
    # Артикул подтверждён, но характеристика прайса (толщина) не заполнена:
    # выбор не подменяет её, а честно фиксирует несовместимость.
    mismatch = project_selections(data, confirmed_articles=("CAT-00302",))
    assert mismatch["ldsp"].entry is None
    assert mismatch["ldsp"].compatibility == "mismatch"
    assert "толщина" in " ".join(mismatch["ldsp"].warnings)

    filled = _catalog()
    next(item for item in filled["ldsp"] if item["id"] == 302)["thickness_mm"] = 16
    selected = project_selections(filled, confirmed_articles=("CAT-00302",))
    assert selected["ldsp"].entry is not None
    assert selected["ldsp"].compatibility == "verified"


def test_estimate_without_confirmed_article_does_not_use_lamarty_sheet():
    row = estimate_real_kitchen(_catalog(), coerce_policy(None))
    assert not any(
        line.get("role") == "ldsp"
        for line in row["procurement"]["lines"]
    )
    assert row["client_price"]["status"] == "blocked"
