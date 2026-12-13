"""Типизированная схема модуля: валидация, провенанс и сохранение полей."""

from __future__ import annotations

import pytest

from app.domain.module_schema import (
    SCHEMA_VERSION,
    ModuleSchemaError,
    ProjectSpec,
    Provenance,
    module_spec_from_dict,
    project_spec_from_modules,
)

FULL_MODULE = {
    "type": "wardrobe",
    "width": 1200,
    "depth": 600,
    "height": 2400,
    "quantity": 2,
    "shelves": 4,
    "partitions": 1,
    "has_plinth": True,
    "plinth_height": 120,
    "has_glass": True,
    "is_corner": False,
    "door_system": "sliding",
    "handle_mode": "gola",
    "material": "ЛДСП EGGER",
    "decor": "H1379",
    "grain_direction": "length",
    "edge_sides": {"front": 0.8, "back": 0.4},
    "hinge_type": "Blum 110",
    "countertop": True,
    "mirror": True,
    "drawer_boxes": True,
    "facades": {"count": 2, "type": "sliding", "material": "МДФ"},
    "drawers": {"count": 3, "type": "legrabox"},
    "options": {"led": True},
    "bbox": {"x": 10, "y": 20, "w": 30, "h": 40, "complete": True},
    "page_id": "page-01",
    "projection_id": "cluster-0",
    "physical_object_id": "obj-1",
    "element_kind": "carcass",
    "parent_id": "item-1",
    "confidence": 0.82,
    "template_key": "tpl:wardrobe_hinged",
    "construction": {"top_mode": "between_sides", "facade_gap": 2},
    "assumptions": ["полки приняты"],
}


def test_full_module_round_trip_preserves_fields() -> None:
    spec = module_spec_from_dict(FULL_MODULE, source="vision", confidence=0.8, page=3)
    legacy = spec.to_legacy_dict()

    assert legacy["width"] == 1200
    assert legacy["depth"] == 600
    assert legacy["height"] == 2400
    assert legacy["quantity"] == 2
    assert legacy["shelves"] == 4
    assert legacy["partitions"] == 1
    assert legacy["has_plinth"] is True
    assert legacy["plinth_height"] == 120
    assert legacy["door_system"] == "sliding"
    assert legacy["handle_mode"] == "gola"
    assert legacy["facades"]["material"] == "МДФ"
    assert legacy["drawers"]["type"] == "legrabox"
    assert legacy["_schema"]["edge_sides"] == {"front": 0.8, "back": 0.4}
    assert legacy["_schema"]["hinge_type"] == "Blum 110"
    assert legacy["_schema"]["version"] == SCHEMA_VERSION
    assert legacy["_schema"]["provenance"]["width"]["source"] == "vision"
    assert legacy["_schema"]["provenance"]["width"]["page"] == 3
    assert legacy["bbox"]["complete"] is True
    assert legacy["page_id"] == "page-01"
    assert legacy["projection_id"] == "cluster-0"
    assert legacy["physical_object_id"] == "obj-1"
    assert legacy["template_key"] == "tpl:wardrobe_hinged"
    assert legacy["construction"]["top_mode"] == "between_sides"
    assert legacy["assumptions"] == ["полки приняты"]
    assert legacy["confidence"] == 0.82


def test_second_round_trip_is_stable() -> None:
    first = module_spec_from_dict(FULL_MODULE).to_legacy_dict()
    second = module_spec_from_dict(first).to_legacy_dict()
    assert second == first


def test_provenance_defaults_to_source() -> None:
    spec = module_spec_from_dict(FULL_MODULE, source="ocr", confidence=0.6)
    provenance = spec.provenance_of("width")
    assert provenance.source == "ocr"
    assert provenance.confidence == 0.6


def test_provenance_from_legacy_is_preserved() -> None:
    raw = dict(FULL_MODULE)
    raw["provenance"] = {
        "width": {"source": "vision", "confidence": 0.9, "page": 2}
    }
    spec = module_spec_from_dict(raw)
    assert spec.provenance_of("width").source == "vision"

    again = module_spec_from_dict(spec.to_legacy_dict())
    assert again.provenance_of("width").page == 2


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"width": 0}, "ширина и высота"),
        ({"height": -10}, "ширина и высота"),
        ({"depth": -1}, "глубина"),
        ({"type": "диван"}, "неизвестный тип"),
        ({"facades": {"count": 1, "type": "штора"}}, "тип фасада"),
        ({"door_system": "карусель"}, "система дверей"),
        ({"handle_mode": "магия"}, "способ открывания"),
        ({"edge_sides": {"сверху": 0.8}}, "торцы"),
        ({"width": 9000}, "нереально"),
    ],
)
def test_invalid_modules_are_rejected(patch, message) -> None:
    raw = {**FULL_MODULE, **patch}
    with pytest.raises(ModuleSchemaError, match=message):
        module_spec_from_dict(raw)


def test_numbers_as_strings_are_accepted() -> None:
    raw = {**FULL_MODULE, "width": "1200", "depth": "600,0".replace(",", ".")}
    spec = module_spec_from_dict(raw)
    assert spec.width_mm == 1200
    assert spec.depth_mm == 600


def test_project_spec_keeps_order_and_schema_version() -> None:
    project = project_spec_from_modules(
        [FULL_MODULE, {**FULL_MODULE, "type": "lower_base", "width": 600}],
        project_id="p1",
        room="Кухня",
    )
    assert isinstance(project, ProjectSpec)
    assert len(project.modules) == 2
    assert project.as_dict()["schema_version"] == SCHEMA_VERSION
    assert project.to_legacy_modules()[0]["type"] == "wardrobe"


def test_empty_project_is_rejected() -> None:
    with pytest.raises(ModuleSchemaError, match="пустой"):
        project_spec_from_modules([])


def test_provenance_rejects_unknown_source() -> None:
    with pytest.raises(ModuleSchemaError, match="источник"):
        Provenance(source="магия")
