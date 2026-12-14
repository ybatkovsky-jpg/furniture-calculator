"""Вариантная CAD-конструкция: толщина фасада, петли, кромка, ящики."""

from __future__ import annotations

from app.services.bazis_variant_construction import (
    build_variant_tree,
    hinge_count_for_door,
)
from tests.test_bazis_tier_estimate import catalog


def _leaf(path, name):
    return {
        "path": path, "name": name, "material": "", "count": None,
        "thickness": 0, "bounds_mm": {"min": [0, 0, 0], "max": [1, 1, 1]},
    }


def tree():
    contour = [{"len": 600}, {"len": 717}, {"len": 600}, {"len": 717}]
    return {"objects": [
        {
            "path": "model.1", "name": "Дверь лв",
            "material": "Фасад 16мм\rF/16", "w": 600, "h": 717,
            "thickness": 16, "contour": contour,
            "butts": [{"sign": "Кр", "material": "Кромка K04x19-S1",
                       "thickness": 0, "width": -1, "elem": 1}],
            "transform": {"origin": [0, 0, 550], "x": [1, 0, 0],
                          "y": [0, 1, 0], "z": [0, 0, 1]},
            "bounds_mm": {"min": [0, 0, 550], "max": [600, 717, 566]},
        },
        {
            "path": "model.2", "name": "Бок",
            "material": "ЛДСП 16мм\rLDSP/16", "w": 500, "h": 700,
            "thickness": 16, "contour": contour,
            "transform": {"origin": [0, 0, 0], "x": [1, 0, 0],
                          "y": [0, 1, 0], "z": [0, 0, 1]},
            "bounds_mm": {"min": [0, 0, 0], "max": [500, 700, 16]},
        },
        _leaf("model.1.1", "Чашка петли"),
        _leaf("model.1.2", "Чашка петли"),
        _leaf("model.1.3", "Ручка-скоба 96мм"),
        {
            "path": "model.3", "name": "Короб ящика х500",
            "material": "Короб ящика", "count": None,
            "bounds_mm": {"min": [0, 100, 0], "max": [500, 220, 500]},
        },
    ]}


def test_hinge_count_rule():
    assert hinge_count_for_door(357) == 2
    assert hinge_count_for_door(900) == 2
    assert hinge_count_for_door(1077) == 3
    assert hinge_count_for_door(1500) == 4


def test_variant_changes_facade_thickness_and_recalculates_articles():
    variant, metadata = build_variant_tree(tree(), "standard", catalog=catalog())
    door = next(obj for obj in variant["objects"] if obj["path"] == "model.1")
    panel = next(obj for obj in variant["objects"] if obj["path"] == "model.2")
    assert door["thickness"] == 18
    assert door["bounds_mm"]["max"][2] == 568
    assert metadata["facade"]["thickness_mm"] == 18
    assert metadata["hinges"]["quantity"] == 2
    assert metadata["hinges"]["article"]
    assert metadata["handles"]["quantity"] == 1
    # Артикул кромки 19 мм выбран из комплектации, длина пересчитана.
    edge = next(item for item in metadata["edges"] if item["width_mm"] == 19)
    assert edge["article"]
    assert abs(edge["length_m"] - 0.717) < 0.001
    # ЛДСП не подменяет роль панели: исходный материал сохранён.
    assert "ЛДСП" in panel["material"]
    # Заводская система не растягивается.
    system = metadata["drawer_systems"][0]
    assert system["resizable"] is False
    assert system["selection_status"] == "drawer_system_geometry_unverified"
