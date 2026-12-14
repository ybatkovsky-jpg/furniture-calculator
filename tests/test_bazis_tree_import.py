"""CAD tree evidence must not masquerade as a verified manufacturing BOM."""

from copy import deepcopy

import pytest

from app.services.bazis_tree_import import tree_to_spec


def panel(**changes):
    row = {"path": "model.0.1.1.1.0", "name": "ШН Бок лв", "w": 520,
           "h": 704.0000000000001, "thickness": 16, "material": "ЛДСП 16мм\rLDSP/16",
           "butts": [{"sign": "Кр КОРПУС 1", "material": "Кромка\rK04x19-S1",
                      "thickness": 0, "width": -1, "elem": 3}],
           "contour": [{"len": 520}, {"len": 704}, {"len": 520}, {"len": 704.0000000000001}]}
    row.update(changes)
    return row


def test_tree_to_spec_panel_edge_hardware():
    objects = [panel(), {"path": "model.1", "name": "Профиль1", "thickness": -30, "material": "Хром"},
               {"path": "model.2", "name": "Петля накладная PS0"},
               {"path": "model.3", "name": "Петля накладная PS0"},
               {"path": "model.4", "name": "Неопознанный элемент"}]
    source = deepcopy(objects)
    spec = tree_to_spec({"objects": objects})
    assert not spec.complete
    product = spec.products[0]
    p = product["panels"][0]
    assert p["material"] == source[0]["material"]
    assert p["source_path"] == source[0]["path"]
    assert p["length_mm"] == 520 and p["width_mm"] == pytest.approx(704)
    e = p["edges"][0]
    assert e["length_mm"] == pytest.approx(704)
    assert e["width_mm"] is None and e["thickness_mm"] is None
    assert e["nominal_from_code"] == {"width_mm": 19.0, "thickness_mm": 0.4}
    assert p["holes"] is None
    h = product["extra_materials"][0]
    assert h["name"] == "Петля накладная PS0" and h["object_count"] == 2
    assert h["quantity"] is None and h["unit"] is None and h["price"] is None
    assert [row["source"] for row in product["object_inventory"]] == source
    assert product["classification_counts"] == {"panel_candidate": 1, "profile_candidate": 1,
                                                "hardware_candidate": 2, "unclassified": 1}
    assert objects == source


def test_tree_to_spec_empty_is_not_complete():
    spec = tree_to_spec({"objects": []})
    assert not spec.complete
    assert "нет листовых панелей" in spec.warnings


def test_missing_tree_not_confused_with_summary_count():
    spec = tree_to_spec({"objects": 936})
    assert not spec.complete
    assert "нет исходного дерева объектов" in spec.warnings


def test_black_ldsp_is_not_discarded_as_metal():
    spec = tree_to_spec({"objects": [panel(material="ЛДСП Чёрный 16мм")]})
    assert len(spec.products[0]["panels"]) == 1


def test_drawer_box_geometry_is_not_sheet_stock():
    spec = tree_to_spec({"objects": [panel(name="Короб ящика Н120", thickness=120)]})
    assert not spec.products[0]["panels"]
    # Готовая система ящиков — не панель ЛДСП и не «короб ящика» для раскроя.
    assert spec.products[0]["classification_counts"] == {"drawer_system_candidate": 1}
    row = spec.products[0]["object_inventory"][0]
    assert row["factory_system"] is True
    assert row["resizable"] is False
    assert row["nominal_width_mm"] is None


def test_nested_drawer_box_counts_once_and_parses_size():
    spec = tree_to_spec({"objects": [
        {"path": "model.1", "name": "Короб ящика х500", "material": "undefined"},
        {"path": "model.1.1", "name": "Короб ящика H120", "material": "undefined"},
        {"path": "model.1.1.1", "name": "Короб ящика Н120", "material": "KB/120",
         "w": 608, "h": 500, "thickness": 120},
    ]})
    counts = spec.products[0]["classification_counts"]
    assert counts == {"drawer_system_candidate": 1, "drawer_system_component": 2}
    assert not spec.products[0]["panels"]
    outer = spec.products[0]["object_inventory"][0]
    assert outer["nominal_width_mm"] == 500
    assert outer["height_mm"] is None


@pytest.mark.parametrize("elem", [-1, 9, True, None])
def test_bad_contour_index_does_not_invent_length(elem):
    row = panel()
    row["butts"][0]["elem"] = elem
    spec = tree_to_spec({"objects": [row]})
    assert spec.products[0]["panels"][0]["edges"][0]["length_mm"] is None
    assert not spec.complete


def test_missing_vs_empty_evidence():
    a = panel(holes=[], butts=[])
    b = panel(path="model.1")
    del b["butts"]
    p, q = tree_to_spec({"objects": [a, b]}).products[0]["panels"]
    assert p["holes"] == [] and p["edges"] == []
    assert q["holes"] is None and q["edges"] is None


def test_holes_are_retained_without_claiming_verified_drilling():
    holes = [{"d": 5, "depth": 12, "x": 37, "y": 60}]
    spec = tree_to_spec({"objects": [panel(holes=holes, texture_orientation="along")]})
    assert spec.products[0]["panels"][0]["holes"] == holes
    assert not spec.complete


def test_reported_edge_dimensions_not_overwritten_by_code():
    row = panel()
    row["butts"][0].update(width=23, thickness=2)
    spec = tree_to_spec({"objects": [row]})
    e = spec.products[0]["panels"][0]["edges"][0]
    assert e["width_mm"] == 23 and e["thickness_mm"] == 2
    assert any("расходится" in warning for warning in spec.warnings)


def test_invalid_geometry_is_preserved_and_flagged():
    spec = tree_to_spec({"objects": [panel(w=float("nan"))]})
    assert not spec.products[0]["panels"]
    assert spec.products[0]["classification_counts"] == {"unresolved_geometry": 1}
    assert not spec.complete


def test_duplicate_paths_warn_without_dropping_nodes():
    spec = tree_to_spec({"objects": [panel(), panel()]})
    assert len(spec.products[0]["object_inventory"]) == 2
    assert any("повтор идентификатора" in warning for warning in spec.warnings)


def test_facade_assembly_with_handle_label_is_not_hardware():
    assembly = {"path": "model.1", "name": "ШН Фасад 16мм, 1Д-ФН лв, ручка верх"}
    facade = panel(path="model.1.0", name="ШН Дверь лв", material="Фасад 16мм")
    handle = {"path": "model.1.1", "name": "Ручка-скоба 96мм"}
    spec = tree_to_spec({"objects": [assembly, facade, handle]})
    product = spec.products[0]
    assert len(product["panels"]) == 1
    assert [row["name"] for row in product["extra_materials"]] == [handle["name"]]
    assert product["object_inventory"][0]["classification"] == "facade_assembly_candidate"
    assert product["object_inventory"][0]["source"] == assembly
    assert not spec.complete


def test_facade_word_does_not_hide_actual_hardware():
    objects = [{"path": "model.1", "name": "Ручка для фасада"},
               {"path": "model.1.0", "name": "Винт"},
               {"path": "model.2", "name": "ШН Фасад, ручка верх"}]
    spec = tree_to_spec({"objects": objects})
    assert {row["name"] for row in spec.products[0]["extra_materials"]} == {
        "Ручка для фасада", "ШН Фасад, ручка верх"
    }
