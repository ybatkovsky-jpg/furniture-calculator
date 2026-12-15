"""Толщина конструктивных панелей совпадает с закупочным материалом."""

from __future__ import annotations

import hashlib
import json

from app.services.bazis_working_library import LIBRARY_DIR, load_library

OLD_MATERIALS = ("LDVP/04", "F/19")


def _records() -> dict[str, dict]:
    library = load_library()
    return {
        item["real_module_id"]: item for item in library["constructions"]
    }


def test_no_old_panel_thickness_materials_remain_in_v6():
    raw = json.loads(
        (LIBRARY_DIR / "raw" / "final_all_modules.json").read_text(
            encoding="utf-8"
        )
    )
    for module_id, tree in raw["items"].items():
        for panel in tree.get("panels") or []:
            material = str(panel.get("material") or "")
            assert not any(old in material for old in OLD_MATERIALS), (
                module_id, panel.get("name"), material
            )
            if "LDVP/03" in material:
                assert float(panel.get("t")) == 3.0
            if "F/18" in material:
                assert float(panel.get("t")) == 18.0


def test_assignments_no_longer_have_thickness_characteristic_notes():
    for module_id, record in _records().items():
        for assignment in record.get("assignments") or []:
            assert not assignment.get("characteristic_note"), (
                module_id, assignment
            )
            design = assignment.get("design_thickness_mm")
            price = assignment.get("price_thickness_mm")
            if design is not None and price is not None:
                assert abs(float(design) - float(price)) < 0.01, (
                    module_id, assignment
                )


def test_all_v6_b3d_hashes_match_records():
    for module_id, record in _records().items():
        assert record["b3d_file"] == f"b3d/{module_id}_v6.b3d"
        path = LIBRARY_DIR / record["b3d_file"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == (
            record["b3d_sha256"]
        )


def test_l1_facade_and_hdf_thickness_are_rebuilt():
    record = _records()["L1"]
    panels = record["elements"]["panels"]
    facades = [
        panel for panel in panels
        if "Фасад 18мм" in str(panel.get("material"))
    ]
    hdf = [
        panel for panel in panels
        if "LDVP/03" in str(panel.get("material"))
    ]
    assert len(facades) == 2
    assert all(float(panel["thickness_mm"]) == 18.0 for panel in facades)
    assert len(hdf) == 1
    assert float(hdf[0]["thickness_mm"]) == 3.0
