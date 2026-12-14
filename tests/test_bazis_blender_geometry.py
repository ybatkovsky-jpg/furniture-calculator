"""Экспорт геометрии БАЗИС в Blender: контур, толщина, ориентация, материалы."""

from __future__ import annotations

import json

from app.services.bazis_blender_geometry import (
    SCHEMA_VERSION,
    build_blender_geometry,
    cad_to_blender_mm,
    export_blender_json,
    validate_geometry_against_tree,
)
from app.services.bazis_kitchen_layout import apply_kitchen_layout, layout_checks


def panel_object(**changes):
    row = {
        "path": "model.1",
        "name": "Полка",
        "material": "ЛДСП 16мм",
        "w": 100,
        "h": 50,
        "thickness": 16,
        "contour": [{"len": 100}, {"len": 50}, {"len": 100}, {"len": 50}],
        "transform": {
            "origin": [10, 20, 30],
            "x": [1, 0, 0],
            "y": [0, 0, 1],
            "z": [0, -1, 0],
        },
    }
    return {**row, **changes}


def test_contour_thickness_and_orientation_reach_blender_json():
    payload = build_blender_geometry({"objects": [panel_object()]})
    assert payload["schema_version"] == SCHEMA_VERSION
    panel = payload["panels"][0]
    assert panel["contour"] == [[0.0, 0.0], [100.0, 0.0], [100.0, 50.0], [0.0, 50.0]]
    assert panel["contour_source"] == "rectangle_from_contour_sides"
    assert panel["thickness_mm"] == 16
    assert panel["transform"]["orientation_source"] == "api_ToGlobal"
    assert panel["transform"]["orientation_confidence"] == "verified_by_cad_api"
    # Локальная Y → глобальная Z, локальная Z (толщина) → -Y.
    assert panel["bounds_mm"]["size"] == [100.0, 16.0, 50.0]
    assert len(panel["mesh"]["vertices"]) == 8
    assert len(panel["mesh"]["faces"]) == 6
    assert panel["material"]["cad_material"] == "ЛДСП 16мм"


def test_non_rectangular_contour_points_are_not_replaced_by_bbox():
    points = [
        [0, 0, 100, 0], [100, 0, 100, 50], [100, 50, 50, 50],
        [50, 50, 50, 100], [50, 100, 0, 100], [0, 100, 0, 0],
    ]
    payload = build_blender_geometry({"objects": [
        panel_object(contour_points=points, contour=[{"len": 1}] * 6)
    ]})
    panel = payload["panels"][0]
    assert panel["contour_source"] == "api_contour_points"
    assert len(panel["contour"]) == 6
    assert [100.0, 100.0] not in panel["contour"]
    assert len(panel["mesh"]["vertices"]) == 12
    assert len(panel["mesh"]["faces"]) == 8


def test_unresolved_orientation_is_skipped_not_guessed():
    row = panel_object()
    row.pop("transform")
    payload = build_blender_geometry({"objects": [row]})
    assert payload["panels"] == []
    assert payload["skipped"][0]["classification"] == "panel_candidate"
    assert "ориентация" in payload["skipped"][0]["reason"]


def test_orientation_can_be_inferred_from_bounds_when_api_axes_absent():
    row = panel_object()
    row.pop("transform")
    row["bounds_mm"] = {"min": [10, 20, 30], "max": [26, 120, 80]}
    payload = build_blender_geometry({"objects": [row]})
    panel = payload["panels"][0]
    assert panel["transform"]["orientation_source"] == "bounds_dimension_permutation"
    assert panel["transform"]["orientation_confidence"] == "inferred"
    # Габарит: 16 (толщина) × 100 × 50.
    assert panel["bounds_mm"]["size"] == [16.0, 100.0, 50.0]


def test_factory_drawer_system_is_not_a_panel_mesh():
    payload = build_blender_geometry({"objects": [{
        "path": "model.1", "name": "Короб ящика х500", "material": "Короб ящика",
        "w": 500, "h": 120, "thickness": 120,
    }]})
    assert payload["panels"] == []
    assert len(payload["factory_systems"]) == 1
    assert payload["factory_systems"][0]["resizable"] is False


def test_export_writes_json(tmp_path):
    target = tmp_path / "geometry.json"
    payload = export_blender_json({"objects": [panel_object()]}, target)
    stored = json.loads(target.read_text(encoding="utf-8"))
    assert stored["summary"]["panels"] == 1
    assert payload["summary"]["contour_sources"] == {"rectangle_from_contour_sides": 1}


def test_broken_contour_is_rejected_not_silently_joined():
    points = [
        [0, 0, 100, 0], [100, 0, 100, 50], [0, 50, 0, 0],
    ]
    payload = build_blender_geometry({"objects": [
        panel_object(contour_points=points, contour=[{"len": 1}] * 3)
    ]})
    assert payload["panels"] == []
    reason = payload["skipped"][0]["reason"]
    assert "разрыв контура" in reason


def test_arc_is_tessellated_not_lost():
    elements = [
        {"type": "line", "p1": [0, 0], "p2": [100, 0]},
        {"type": "arc", "p1": [100, 0], "p2": [0, 0],
         "center": [50, 0], "dir": True},
    ]
    payload = build_blender_geometry({"objects": [
        panel_object(contour_elements=elements, contour=[{"len": 1}] * 2)
    ]})
    panel = payload["panels"][0]
    assert panel["contour_source"] == "api_contour_elements"
    assert len(panel["contour"]) > 10
    # Точка на верхней дуге присутствует, окружность не превратилась в хорду.
    assert any(point[1] > 40 for point in panel["contour"])


def test_unsupported_contour_element_is_not_dropped_silently():
    elements = [
        {"type": "line", "p1": [0, 0], "p2": [100, 0]},
        {"type": "other", "eltype": "3"},
    ]
    payload = build_blender_geometry({"objects": [
        panel_object(contour_elements=elements, contour=[{"len": 1}] * 2)
    ]})
    assert payload["panels"] == []
    assert "не поддержан" in payload["skipped"][0]["reason"]


def test_world_bounds_of_mesh_match_source_geometry():
    row = panel_object()
    row["bounds_mm"] = {"min": [10, 4, 30], "max": [110, 20, 80]}
    tree = {"objects": [row]}
    payload = build_blender_geometry(tree)
    assert validate_geometry_against_tree(payload, tree) == []
    assert cad_to_blender_mm((650, 858, 600)) == (650.0, -600.0, 858.0)


def test_kitchen_layout_has_work_zone_and_adjacencies():
    assert layout_checks() == []
    tree = {"objects": [{
        "path": "model.4", "name": "Верхний шкаф",
        "bounds_mm": {"min": [0, 858, 0], "max": [450, 1938, 346]},
        "transform": {"origin": [0, 858, 0], "x": [1, 0, 0],
                      "y": [0, 1, 0], "z": [0, 0, 1]},
    }]}
    moved = apply_kitchen_layout(tree)
    obj = moved["objects"][0]
    assert obj["bounds_mm"]["min"] == [550.0, 1500.0, 0.0]
    assert obj["transform"]["origin"] == [550.0, 1500.0, 0.0]


def test_handle_and_hinge_leaves_become_metal_proxies():
    payload = build_blender_geometry({"objects": [
        panel_object(),
        {"path": "model.2", "name": "Ручка-скоба 96мм", "count": None,
         "thickness": 0, "bounds_mm": {"min": [0, 100, 0], "max": [96, 112, 10]}},
        {"path": "model.3", "name": "Чашка петли", "count": None,
         "thickness": 0, "bounds_mm": {"min": [0, 100, 0], "max": [35, 135, 12]}},
        {"path": "model.4", "name": "Евровинт 7x50", "count": None,
         "thickness": 0, "bounds_mm": {"min": [0, 0, 0], "max": [7, 50, 7]}},
    ]})
    proxies = payload["hardware_proxies"]
    assert {item["kind"] for item in proxies} == {"handle", "hinge"}
    assert all(item["material"] == "metal" for item in proxies)
    assert payload["summary"]["hardware_proxies"] == 2
