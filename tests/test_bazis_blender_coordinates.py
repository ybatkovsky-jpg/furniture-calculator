"""The mesh and camera must share the same CAD-to-Blender basis."""
import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def convert(monkeypatch):
    monkeypatch.setitem(sys.modules, "bpy", ModuleType("bpy"))
    path = Path(__file__).resolve().parents[1] / "docs/bazis/blender/build_scene.py"
    spec = importlib.util.spec_from_file_location("bazis_blender_scene_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.bazis_to_blender_mm


def test_cad_vertical_becomes_blender_vertical(convert):
    assert convert((0, 2180, 0)) == (0, 0, 2180)
    assert convert((650, 858, 600)) == (650, -600, 858)


def test_front_faces_camera_side(convert):
    assert convert((0, 0, 600)) == (0, -600, 0)


def test_rotation_preserves_distance_and_handedness(convert):
    a = (12, 34, 56)
    b = (-78, 90, 12)
    assert math.dist(a, b) == pytest.approx(math.dist(convert(a), convert(b)))
    x, y, z = [convert(v) for v in [(1, 0, 0), (0, 1, 0), (0, 0, 1)]]
    cross = (x[1]*y[2]-x[2]*y[1], x[2]*y[0]-x[0]*y[2], x[0]*y[1]-x[1]*y[0])
    assert cross == z
