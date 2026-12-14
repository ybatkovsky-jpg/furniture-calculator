"""Короткий перечень данных и предложения по разделению прайса."""

from __future__ import annotations

import sqlite3

from scripts.bazis_missing_data import build_shortlist
from scripts.bazis_price_split_proposals import proposals


def test_shortlist_deduplicates_cad_objects_and_collects_hinge_articles():
    tiers = [
        {
            "tier": "base",
            "missing": [
                {
                    "source": "ЛДСП 16мм\rLDSP/16",
                    "reason": "no_compatible_tier_material",
                    "source_refs": ["model.1", "model.2"],
                },
                {
                    "source": "Евровинт 7х50",
                    "reason": "hardware_purchase_quantity_unverified",
                    "source_refs": [],
                },
                {
                    "source": "Короб ящика х500",
                    "reason": "drawer_system_geometry_unverified",
                    "source_refs": ["model.9"],
                },
            ],
            "selections": {"hinges": {"article": "CAT-00109"}},
        },
        {
            "tier": "standard",
            "missing": [
                {
                    "source": "ЛДСП 16мм\rLDSP/16",
                    "reason": "no_compatible_tier_material",
                    "source_refs": ["model.1", "model.2"],
                },
                {
                    "source": "Уголок",
                    "reason": "hardware_purchase_quantity_unverified",
                    "source_refs": [],
                },
            ],
            "selections": {"hinges": {"article": "CAT-00112"}},
        },
    ]
    items = build_shortlist(tiers)
    by_key = {item["key"]: item for item in items}
    assert by_key["ldsp16"]["cad_object_count"] == 2
    assert by_key["ldsp16"]["affects_tiers"] == ["base", "standard"]
    assert by_key["hardware_quantities"]["cad_object_count"] == 2
    assert by_key["hardware_quantities"]["unique_sources"] == [
        "евровинты", "уголки"
    ]
    assert by_key["drawer_dims"]["cad_object_count"] == 1
    assert by_key["hinge_specs"]["articles"] == ["CAT-00109", "CAT-00112"]
    # Один и тот же объект из двух комплектаций не создаёт две потребности.
    assert len([item for item in items if item["key"] == "ldsp16"]) == 1


def test_price_split_proposals_are_specific_and_read_only(tmp_path):
    db = tmp_path / "price.db"
    connection = sqlite3.connect(db)
    connection.execute(
        "create table price_items (id integer primary key, name text, "
        "category text, brand text, unit_price real, price_unit text, "
        "thickness_mm real, sheet_width_mm real, sheet_height_mm real, "
        "metadata_json text, sku text, internal_id text, is_active integer)"
    )
    rows = [
        (302, "LAMARTY однотон", "ЛДСП", "LAMARTY", 5100, "лист",
         None, 2800, 2070, None, None, "CAT-00302", 1),
        (512, "КРОМКА EGGER ABC 43mm", "Кромка", "EGGER", None, "м",
         None, None, None, None, None, "CAT-00512", 1),
        (496, "Столешница ЛДСП", "Подрядчики", None, 10000, "шт",
         None, None, None, None, None, "CAT-00496", 1),
        (380, "Ящик с 1м релингом", "Ящики", None, 4178, "м",
         None, None, None, None, None, "CAT-00380", 1),
    ]
    connection.executemany(
        "insert into price_items values (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows
    )
    connection.commit()
    before = connection.execute("select count(*) from price_items").fetchone()[0]
    connection.close()

    items = proposals(db)
    kinds = {item["kind"] for item in items}
    assert {"ldsp_thickness", "edge_43", "tabletop_unit", "drawer_unit"} <= kinds
    lamarty = next(item for item in items
                   if item["price_item_id"] == 302 and item["kind"] == "ldsp_thickness")
    assert [child["thickness_mm"] for child in lamarty["proposed_split"]] == [16, 32]
    assert "проверить" in lamarty["proposed_split"][0]["action"]
    edge = next(item for item in items if item["price_item_id"] == 512)
    assert edge["proposed_split"][0]["width_mm"] == 43
    assert edge["proposed_split"][0]["unit_price"] is None
    table = next(item for item in items if item["price_item_id"] == 496)
    assert {child["price_unit"] for child in table["proposed_split"]} == {"м²", "шт"}

    connection = sqlite3.connect(db)
    assert connection.execute("select count(*) from price_items").fetchone()[0] == before
    connection.close()
