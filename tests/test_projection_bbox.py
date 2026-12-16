"""P2: полный bbox, классификация элементов, дедупликация, шаблоны."""

from __future__ import annotations

from app.services.image_analyzer import GeminiImageAnalyzer, RecognizedModule
from app.services.projection_dedup import deduplicate_modules
from app.services.scale_calc import ScaledFacade, calculate_scaled_facades
from app.services.template_selector import select_template


def _facade(kind="door", x=0, y=10, w=20, h=40, width=600):
    return ScaledFacade(
        zone="lower",
        width_mm=width,
        height_mm=716,
        bbox_x_pct=x,
        bbox_w_pct=w,
        bbox_y_pct=y,
        bbox_h_pct=h,
        element_kind=kind,
    )


def test_non_door_elements_are_preserved_as_children() -> None:
    analyzer = GeminiImageAnalyzer()
    modules = analyzer._facades_to_modules(
        [_facade("door"), _facade("panel", x=20), _facade("niche", x=40)]
    )
    assert len(modules) == 3
    children = [
        child["kind"]
        for module in modules for child in module.children
    ]
    assert children == ["door", "panel", "niche"]


def test_full_bbox_is_kept() -> None:
    analyzer = GeminiImageAnalyzer()
    modules = analyzer._facades_to_modules([_facade(y=10, h=40)])
    bbox = modules[0].bbox
    assert bbox == {
        "x": 0,
        "y": 10,
        "w": 20,
        "h": 40,
        "source": "facade_bbox",
        "complete": True,
    }


def test_scaled_facade_parses_y_h_and_kind() -> None:
    scaled = calculate_scaled_facades(
        [
            {
                "zone": "lower",
                "bbox_x_pct": 0,
                "bbox_w_pct": 50,
                "bbox_y_pct": 20,
                "bbox_h_pct": 30,
                "kind": "panel",
            }
        ],
        total_width_mm=600,
    )
    assert scaled[0].bbox_y_pct == 20
    assert scaled[0].bbox_h_pct == 30
    assert scaled[0].element_kind == "panel"


def test_projection_duplicate_is_merged() -> None:
    first = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        facades={"count": 1},
        bbox={"x": 0, "y": 0, "w": 20, "h": 40, "complete": True},
    )
    second = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        facades={"count": 1},
        bbox={"x": 0, "y": 0, "w": 20, "h": 40, "complete": True},
    )
    result = deduplicate_modules([first, second])
    assert len(result) == 1
    assert result[0].quantity == 1
    assert "количество не суммировано" in " ".join(result[0].assumptions)


def test_incomplete_bbox_is_not_deduplicated() -> None:
    first = RecognizedModule(
        type="lower_base", width=600, depth=560, height=716,
        bbox={"x": 0, "w": 20, "complete": False},
    )
    second = RecognizedModule(
        type="lower_base", width=600, depth=560, height=716,
        bbox={"x": 0, "w": 20, "complete": False},
    )
    assert len(deduplicate_modules([first, second])) == 2


def test_different_pages_are_not_deduplicated() -> None:
    first = RecognizedModule(
        type="lower_base", width=600, depth=560, height=716,
        page_id="page-1",
        bbox={"x": 0, "y": 0, "w": 20, "h": 40, "complete": True},
    )
    second = RecognizedModule(
        type="lower_base", width=600, depth=560, height=716,
        page_id="page-2",
        bbox={"x": 0, "y": 0, "w": 20, "h": 40, "complete": True},
    )
    assert len(deduplicate_modules([first, second])) == 2


def test_same_column_on_two_projections_is_not_deleted_by_x_alone() -> None:
    front = RecognizedModule(
        type="penal",
        width=250,
        depth=560,
        height=2490,
        facades={"count": 1},
        bbox={"x": 37, "y": 11, "w": 5, "h": 12, "complete": True},
    )
    side = RecognizedModule(
        type="penal",
        width=250,
        depth=560,
        height=2490,
        facades={"count": 1},
        bbox={"x": 37, "y": 23, "w": 5, "h": 22, "complete": True},
    )
    result = deduplicate_modules([front, side])
    assert len(result) == 2


def test_incomplete_bbox_sets_quality_flag() -> None:
    analyzer = GeminiImageAnalyzer()
    module = RecognizedModule(
        type="lower_base",
        width=600,
        depth=560,
        height=716,
        bbox={"x": 0, "w": 20, "complete": False},
    )
    meta = analyzer._build_meta([module], 600, {}, "Кухня")
    assert meta["bbox_complete_share"] == 0.0
    assert any("bbox" in flag for flag in meta["quality_flags"])


def test_critical_coverage_sets_critical_flag() -> None:
    analyzer = GeminiImageAnalyzer()
    module = RecognizedModule(
        type="lower_base",
        width=100,
        depth=560,
        height=716,
        bbox={"x": 0, "y": 0, "w": 5, "h": 40, "complete": True},
    )
    meta = analyzer._build_meta([module], 1800, {}, "Кухня")
    assert meta["critical"] is True
    assert meta["quality_score"] <= 0.5
    assert any("цепочка" in flag for flag in meta["quality_flags"])


def test_template_selection_matches_filling() -> None:
    single = RecognizedModule(type="lower_base", width=600, depth=560, height=716, facades={"count": 1})
    double = RecognizedModule(type="lower_base", width=1000, depth=560, height=716, facades={"count": 2})
    drawers = RecognizedModule(type="lower_base", width=600, depth=560, height=716, drawers={"count": 3})
    assert select_template(single)[0] == "lower_door"
    assert select_template(double)[0] == "lower_double"
    assert select_template(drawers)[0] == "drawer_unit"
    assert select_template(single)[2]
