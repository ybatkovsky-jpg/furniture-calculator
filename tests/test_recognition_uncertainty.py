"""Неопределённые параметры распознавания доходят до менеджера."""

from __future__ import annotations

from pathlib import Path

from app.services.image_analyzer import RecognizedModule
from app.services.recognition_uncertainty import (
    annotate_module,
    annotate_modules,
    confirmation_questions,
)


def _module(**overrides) -> RecognizedModule:
    payload = dict(
        type="lower_base",
        width=600,
        depth=560,
        height=720,
        facades={"count": 2, "type": "doors"},
        drawers=None,
        shelves=0,
    )
    payload.update(overrides)
    return RecognizedModule(**payload)


def test_uncertain_fields_are_marked_without_inventing_values():
    module = _module()
    fields = annotate_module(module)
    assert "depth" in fields
    assert "shelves" in fields
    assert "niches" in fields
    assert "materials" in fields
    assert "width" not in fields
    assert "height" not in fields
    assert module.needs_confirmation is True
    assert module.shelves == 0
    assert module.niches is None


def test_drawer_fronts_are_flagged_as_ambiguous_facade_kind():
    module = _module(
        facades={"count": 4, "type": "doors"},
        drawers={"count": 4},
    )
    fields = annotate_module(module)
    assert "facade_kind" in fields


def test_confirmed_module_has_no_uncertain_fields():
    module = _module(
        facades={"count": 2, "type": "doors"},
        drawers=None,
        shelves=2,
        niches=0,
        materials=["EGGER H1379"],
        depth_source="measured",
    )
    assert annotate_module(module) == []
    assert module.needs_confirmation is False


def test_summary_and_manager_questions_are_serializable():
    modules = [_module(), _module(width=0)]
    summary = annotate_modules(modules)
    assert len(summary) == 2
    assert summary[0]["uncertain_fields"]
    assert "width" in summary[1]["uncertain_fields"]
    questions = confirmation_questions(modules)
    assert len(questions) == 2
    assert "подтвердите" in questions[0]


def test_prompt_copies_are_synchronized():
    from app.services import image_analyzer

    text = Path("prompts/unified.txt").read_text(encoding="utf-8")
    assert text == image_analyzer._UNIFIED_PROMPT_V2_EMBEDDED
    assert "НЕОПРЕДЕЛЁННЫЕ ПАРАМЕТРЫ" in text


def test_web_module_row_exposes_uncertain_fields():
    from app.web.server import _module_row

    module = _module()
    annotate_module(module)
    row = _module_row(module)
    assert row["needs_confirmation"] is True
    assert "depth" in row["uncertain_fields"]
    assert "shelves" in row["uncertain_fields"]


def test_empty_current_answer_can_fall_back_to_previous_cache(
    tmp_path, monkeypatch
):
    from app.services import recognition_cache

    monkeypatch.setattr(recognition_cache, "CACHE_DIR", tmp_path)
    image = tmp_path / "page.jpg"
    image.write_bytes(b"fake-image-for-cache-key")
    recognition_cache.save(
        image,
        "старый промпт",
        {
            "modules": [{
                "type": "lower_base", "width": 600,
                "depth": 560, "height": 720,
            }],
        },
        approved=False,
        attempts=1,
    )
    found = recognition_cache.load_previous_nonempty(image, "новый промпт")
    assert found is not None
    payload, filename = found
    assert payload["data"]["modules"]
    assert filename.startswith(recognition_cache.image_key(image))
