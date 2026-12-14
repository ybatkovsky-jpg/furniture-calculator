"""Контур B REAL-KITCHEN-02: проверенные библиотечные конструкции БАЗИС."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.bazis_real_kitchen_b import (
    confirmed_b_modules,
    estimate_contour_b,
    unconfirmed_b_modules,
)
from app.services.pricing_policy import coerce_policy
from scripts.bazis_module_selector import digest
from tests.test_bazis_tier_estimate import catalog


def _library_modules() -> list[dict]:
    modules = confirmed_b_modules()
    for module in modules:
        module["construction_id"] = f"reviewed_{module['id']}"
    return modules


def _manifest(tmp_path: Path) -> tuple[list[dict], Path, Path]:
    library = tmp_path / "library"
    library.mkdir()
    modules = _library_modules()
    rows = []
    for index, module in enumerate(modules):
        filename = f"module_{index}.b3d"
        (library / filename).write_bytes(f"mock b3d {index}".encode())
        rows.append({
            "id": f"lib-{module['id']}",
            "type": module["type"],
            "construction_id": module["construction_id"],
            "features": {
                "facades": module["facades"],
                "drawers": module["drawers"],
            },
            "root": "library",
            "path": filename,
            "status": "reviewed",
            "sha256": digest(library / filename),
            "reviewed_by": "fixture",
            "evidence": "fixture",
            "measured_mm": {
                "width": module["width_mm"],
                "height": module["height_mm"],
                "depth": module["depth_mm"],
            },
        })
    manifest = tmp_path / "reviewed_modules.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "modules": rows}),
        encoding="utf-8",
    )
    index = tmp_path / "B3D_INDEX.csv"
    index.write_text("path,name,level\n", encoding="utf-8-sig")
    return modules, manifest, library


def _library_tree() -> dict:
    return {
        "objects": [
            {
                "path": "lib.panel.1",
                "name": "Бок",
                "material": "ЛДСП 16мм\rLDSP/16",
                "w": 600,
                "h": 700,
                "thickness": 16,
                "contour": [
                    {"len": 600}, {"len": 700},
                    {"len": 600}, {"len": 700},
                ],
                "butts": [],
                "transform": {
                    "origin": [0, 0, 0],
                    "x": [1, 0, 0],
                    "y": [0, 1, 0],
                    "z": [0, 0, 1],
                },
                "bounds_mm": {
                    "min": [0, 0, 0], "max": [600, 700, 16],
                },
            },
        ],
    }


def test_confirmed_b_modules_exclude_visual_guesses():
    confirmed = {row["id"] for row in confirmed_b_modules()}
    unconfirmed = {row["id"] for row in unconfirmed_b_modules()}
    assert confirmed == {"U1", "U2", "L1", "L2", "L3"}
    assert unconfirmed == {"T1", "U3", "L4"}
    assert all("construction_id" not in row or row["construction_id"] is None
               for row in confirmed_b_modules())


def test_b_without_reviewed_library_is_blocked_and_never_uses_generator(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("собственный генератор не должен вызываться")

    monkeypatch.setattr(
        "app.services.bazis_real_kitchen.build_real_kitchen_tree", forbidden
    )
    result = estimate_contour_b(catalog(), coerce_policy(None))
    assert result["status"] == "blocked"
    assert result["experimental_fallback"] is False
    assert result["used_verified_library"] is False
    assert result["blocked_reasons"][0]["code"] == "reviewed_library_not_configured"
    assert {row["id"] for row in result["unconfirmed_modules"]} == {"T1", "U3", "L4"}


def test_b_selects_only_exact_reviewed_library_modules(tmp_path):
    modules, manifest, library = _manifest(tmp_path)
    result = estimate_contour_b(
        catalog(), coerce_policy(None),
        modules=modules, manifest=manifest, index=tmp_path / "B3D_INDEX.csv",
        roots={"library": library}, staging_dir=tmp_path / "job",
        tree_provider=None,
    )
    assert result["used_verified_library"] is True
    assert len(result["selected_modules"]) == 5
    assert {row["id"] for row in result["selected_modules"]} == {
        f"lib-{module['id']}" for module in modules
    }
    assert all(Path(row["path"]).is_file() for row in result["selected_modules"])
    # Дерево из БАЗИС ещё не выгружено: расчёт не подменяется генератором.
    assert result["status"] == "blocked"
    assert result["blocked_reasons"][0]["code"] == "library_tree_export_required"
    assert result["experimental_fallback"] is False


def test_b_estimates_verified_library_tree(tmp_path):
    modules, manifest, library = _manifest(tmp_path)
    row = estimate_contour_b(
        catalog(), coerce_policy(None),
        modules=modules, manifest=manifest, index=tmp_path / "B3D_INDEX.csv",
        roots={"library": library}, staging_dir=tmp_path / "job",
        tree_provider=lambda selected: _library_tree(),
    )
    assert row["contour"] == "B"
    assert row["used_verified_library"] is True
    assert row["experimental_fallback"] is False
    assert row["financial"]["purchase_known"] > 0
    assert row["client_price"]["status"] == "blocked"
    assert row["selected_modules"]


def test_b_generator_is_explicit_experimental_fallback_only(monkeypatch):
    calls = {"count": 0}
    original = __import__(
        "app.services.bazis_real_kitchen", fromlist=["build_real_kitchen_tree"]
    ).build_real_kitchen_tree

    def spy(*args, **kwargs):
        calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        "app.services.bazis_real_kitchen.build_real_kitchen_tree", spy
    )
    row = estimate_contour_b(
        catalog(), coerce_policy(None), allow_experimental_fallback=True
    )
    assert calls["count"] == 1
    assert row["experimental_fallback"] is True
    assert row["used_verified_library"] is False
    assert row["status"] == "experimental_fallback"
    assert row["client_price"]["status"] == "blocked"
    assert "резервный" in row["note"]
