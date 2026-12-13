"""Импорт дерева БАЗИС в BazisSpec."""

from __future__ import annotations

from app.services.bazis_tree_import import tree_to_spec


def test_tree_to_spec_panel_edge_hardware() -> None:
    tree = {
        "objects": [
            {
                "name": "Бок",
                "w": 500,
                "h": 700,
                "thickness": 16,
                "material": "ЛДСП 16мм",
                "butts": [{"elem": 0, "material": "Кромка", "width": -1, "thickness": 0}],
                "contour": [{"len": 700}],
            },
            {"name": "Профиль1", "w": 0, "h": 0, "thickness": -30, "material": "Хром"},
            {"name": "Петля накладная PS0"},
        ]
    }
    spec = tree_to_spec(tree)
    assert spec.complete
    assert len(spec.products) == 1
    product = spec.products[0]
    assert len(product["panels"]) == 1
    panel = product["panels"][0]
    assert panel["length_mm"] == 500
    assert panel["width_mm"] == 700
    assert panel["edges"][0]["length_mm"] == 700
    assert product["extra_materials"][0]["name"] == "Петля накладная PS0"


def test_tree_to_spec_empty_is_not_complete() -> None:
    spec = tree_to_spec({"objects": []})
    assert not spec.complete
    assert spec.warnings == ["нет листовых панелей"]
