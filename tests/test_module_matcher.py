"""P2.1: подбор библиотечного модуля под распознанную конструкцию."""

from __future__ import annotations

from app.services.image_analyzer import RecognizedModule
from app.services.module_matcher import (
    apply_best,
    best_module,
    load_library,
    ranked_modules,
)


def test_library_has_confirmed_and_primitives() -> None:
    library = load_library()
    assert len(library) >= 31
    assert sum(1 for item in library if item.get("confirmed")) >= 10
    assert any(item["id"].startswith("prim:") for item in library)
    assert any(item["id"].startswith("rec:") for item in library)


def test_best_module_matches_lower_door() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        facades={"count": 1, "type": "doors"},
        drawers={"count": 0},
    )
    found = best_module(module)
    assert found is not None
    assert found["functional_type"] == "lower_base"


def test_apply_best_sets_template_and_construction() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        facades={"count": 1, "type": "doors"},
        drawers={"count": 0},
    )
    entry = apply_best(module)
    assert entry is not None
    assert module.template_key
    assert module.construction


def test_top_modules_returns_alternatives() -> None:
    module = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        facades={"count": 1, "type": "doors"},
        drawers={"count": 0},
    )
    ranked = ranked_modules(module, limit=3)
    assert len(ranked) >= 2
    assert ranked[0]["score"] >= ranked[1]["score"]


def test_unknown_type_has_no_match() -> None:
    module = RecognizedModule(type="unknown_kind", width=600, depth=560, height=716)
    assert best_module(module) is None
