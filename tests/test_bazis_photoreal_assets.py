"""Текстуры и Cycles-скрипт фотореалистичной визуализации присутствуют."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_photoreal_textures_exist_and_are_not_empty():
    names = {
        "ldsp_tomle_white.png", "ldsp_lamarty_oak.png", "ldsp_egger_grey.png",
        "facade_pvc_white.png", "facade_acrylic_matte.png",
        "facade_acrylic_gloss.png", "countertop_graphite.png",
        "metal_brushed.png", "floor_wood.png", "wall_plaster.png",
        "backsplash_tile.png",
    }
    directory = ROOT / "docs" / "bazis" / "textures"
    for name in names:
        path = directory / name
        assert path.is_file(), name
        assert path.stat().st_size > 1_000, name


def test_photoreal_script_uses_cycles_and_textures():
    text = (ROOT / "docs" / "bazis" / "blender" / "build_photoreal.py").read_text(
        encoding="utf-8"
    )
    assert 'scene.render.engine = "CYCLES"' in text
    assert "hardware_proxies" in text
    assert "metal_brushed.png" in text
