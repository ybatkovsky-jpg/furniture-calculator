"""TANDEM 500: документация производителя, отверстия и зазоры L3."""

from __future__ import annotations

import json

from app.services.bazis_tandem import (
    TANDEM_560H_NL500,
    expected_back_holes,
    expected_side_holes,
    runner_side_hole_offsets,
    tandem_clearance_report,
)
from app.services.bazis_working_library import LIBRARY_DIR, load_library


def _l3_tree() -> dict:
    raw = json.loads(
        (LIBRARY_DIR / "raw" / "final_all_modules.json").read_text(
            encoding="utf-8"
        )
    )
    return raw["items"]["L3"]


def test_manufacturer_data_is_explicit_and_sourced():
    assert TANDEM_560H_NL500["manufacturer_article"] == "560H5000B"
    assert TANDEM_560H_NL500["nominal_length_mm"] == 500
    assert TANDEM_560H_NL500["minimum_inner_depth_mm"] == 503
    assert TANDEM_560H_NL500["drawer_length_mm"] == 490
    assert TANDEM_560H_NL500["drawer_side_thickness_mm"] == [11.0, 16.0]
    assert TANDEM_560H_NL500["base_recess_from_side_lower_edge_mm"] == 13.0
    assert TANDEM_560H_NL500["lowest_drawer_side_above_cabinet_bottom_mm"] == 14.5
    assert TANDEM_560H_NL500["runner_fixing_line_above_cabinet_bottom_mm"] == 37.0
    assert TANDEM_560H_NL500["back_hole_depth_mm"] == 10.0
    assert runner_side_hole_offsets() == [37.0, 69.0, 261.0]
    assert TANDEM_560H_NL500["front_cutout_mm"] is None
    assert len(TANDEM_560H_NL500["sources"]) >= 3


def test_expected_hole_geometry_follows_manufacturer():
    side = expected_side_holes(
        drawer_base_underside_y_mm=143.5,
        box_front_z_mm=560.0,
        side_inner_x_mm=16.0,
        side="left",
    )
    assert [round(item["z_mm"], 1) for item in side] == [523.0, 491.0, 299.0]
    assert all(item["y_mm"] == 153.0 for item in side)
    assert all(item["diameter_mm"] == 5.0 for item in side)
    assert all(item["direction"] == [-1.0, 0.0, 0.0] for item in side)
    back = expected_back_holes(
        back_lower_edge_y_mm=130.5,
        back_rear_face_z_mm=70.0,
        inner_left_x_mm=37.0,
        inner_right_x_mm=563.0,
    )
    assert [item["x_mm"] for item in back] == [44.0, 556.0]
    assert all(item["y_mm"] == 141.5 for item in back)
    assert all(item["depth_mm"] == 10.0 for item in back)


def test_l3_has_four_tandem_drawers_with_mounting_holes_and_clearances():
    tree = _l3_tree()
    report = tandem_clearance_report(
        tree["panels"],
        cabinet_bottom_y_mm=116.0,
        cabinet_top_y_mm=804.0,
        cabinet_left_x_mm=16.0,
        cabinet_right_x_mm=584.0,
        cabinet_front_z_mm=560.0,
        back_panel_front_z_mm=20.0,
    )
    assert report["drawer_count"] == 4
    assert report["ok"] is True
    assert report["issues"] == []
    checks = {item["name"]: item for item in report["checks"]}
    assert checks["inner_depth"]["actual_mm"] == 540.0
    assert checks["lowest_drawer_clearance"]["actual_mm"] == 14.5
    assert checks["side_mounting_holes"]["found"] == 24
    assert checks["back_panel_holes"]["found"] == 8
    for drawer in report["drawers"]:
        assert drawer["side_length_z_mm"] == 490.0
        assert drawer["base_recess_mm"] == 13.0
        assert drawer["inner_width_mm"] == 526.0


def test_l3_record_keeps_real_tandem_article_and_b3d_hash():
    library = load_library()
    record = next(
        item for item in library["constructions"]
        if item["real_module_id"] == "L3"
    )
    assert record["b3d_file"] == "b3d/L3_v6.b3d"
    assert (LIBRARY_DIR / record["b3d_file"]).is_file()
    tandem = [
        line for line in record["procurement"]["lines"]
        if line["price_item_id"] == 429
    ]
    assert len(tandem) == 1
    assert tandem[0]["article"] == "CAT-00429"
    assert float(tandem[0]["quantity"]) == 4.0
    assert {item["source"] for item in record["missing"]} == {
        "Фиксатор задней стенки\rFZS",
        "Шуруп 4х25\rS-4x25",
        "Гвоздь 2х20\rGv-2x20",
        "Демпфер силиконовый\rDS",
    }
