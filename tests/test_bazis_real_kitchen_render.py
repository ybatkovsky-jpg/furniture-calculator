"""Проверка реальных визуализаций REAL-KITCHEN-02 и их исходников."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "docs" / "audit" / "2026-12-14"


def test_real_kitchen_textures_and_script_exist():
    textures = ROOT / "docs" / "bazis" / "textures"
    names = {
        "ldsp_lamarty_white.png",
        "facade_evogloss_bianco.png",
        "countertop_grandex_d315.png",
        "backsplash_teal.png",
        "appliance_black_glass.png",
    }
    for name in names:
        path = textures / name
        assert path.is_file(), name
        assert path.stat().st_size > 1_000, name
    script = (
        ROOT / "docs" / "bazis" / "blender" / "build_real_kitchen.py"
    ).read_text(encoding="utf-8")
    assert "CYCLES" in script
    assert "CONTEXT_NOTE" in script
    assert "use_uv=True" in script
    assert "P101" in script
    assert "decorative_context" in script
    assert 'parser.add_argument("--samples", type=int, default=48)' in script


def test_real_kitchen_renders_are_nonempty_1280x800():
    for name in (
        "REAL_KITCHEN_02_main_2026-12-14.png",
        "REAL_KITCHEN_02_left_2026-12-14.png",
    ):
        path = AUDIT / name
        assert path.is_file(), name
        with Image.open(path) as image:
            assert image.size == (1280, 800)
            stat = ImageStat.Stat(image.convert("RGB"))
            # Не пустой кадр: есть и светлые панели, и тёмные тени/техника.
            assert max(stat.stddev) > 10.0
