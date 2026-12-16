"""Этап 8: остаточные дефекты распознавания и происхождение элементов."""

from __future__ import annotations

import json
from pathlib import Path

from app.services import recognition_cache
from app.services.image_analyzer import GeminiImageAnalyzer
from app.services.observation_grouping import FrontObservation
from app.services.projections import select_main_projection
from app.services.recognition_cache import module_to_dict
from app.services.recognition_replay import reprocess_observation
from app.services.scale_calc import ScaledFacade

FIXTURE = Path(__file__).parent / "fixtures" / "recognition" / "e2e03_observation.json"


def _raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_front_observation_has_bbox_dict_contract():
    observation = FrontObservation(
        index=1,
        source_index=7,
        zone="upper",
        kind="glass",
        bbox_x_pct=10,
        bbox_y_pct=20,
        bbox_w_pct=30,
        bbox_h_pct=40,
        origin="proposed",
        synthetic=True,
    )
    bbox = observation.bbox_dict()
    assert bbox["x"] == 10 and bbox["y"] == 20
    assert bbox["w"] == 30 and bbox["h"] == 40
    assert bbox["complete"] is True
    assert bbox["source"] == "observation_geometry"
    assert bbox["id"] == 7
    assert bbox["origin"] == "proposed"
    assert bbox["synthetic"] is True


def test_source_ids_survive_projection_selection_and_are_in_dropped_list():
    def facade(x: float, source_index: int) -> ScaledFacade:
        return ScaledFacade(
            zone="lower",
            width_mm=100,
            height_mm=700,
            bbox_x_pct=x,
            bbox_w_pct=10,
            bbox_y_pct=50,
            bbox_h_pct=20,
            source_index=source_index,
        )

    left = [facade(0, 11), facade(10, 12)]
    right = [facade(40, 21)]
    chosen, info = select_main_projection(left + right, 1200)
    assert chosen == left
    assert [item.source_index for item in chosen] == [11, 12]
    assert info["kept_indices"] == [11, 12]
    assert {item["index"] for item in info["dropped_observations"]} == {21}


def test_facade_to_modules_uses_source_ids_for_glass_and_drawers():
    facades = [
        ScaledFacade(
            zone="lower", width_mm=600, height_mm=820,
            bbox_x_pct=0, bbox_w_pct=50, bbox_y_pct=50, bbox_h_pct=25,
            element_kind="drawer", source_index=5,
        ),
        ScaledFacade(
            zone="lower", width_mm=600, height_mm=820,
            bbox_x_pct=50, bbox_w_pct=50, bbox_y_pct=50, bbox_h_pct=25,
            element_kind="door", source_index=9,
        ),
    ]
    modules = GeminiImageAnalyzer()._facades_to_modules(
        facades,
        glass_indices={9},
        drawer_indices={5},
        drawer_counts={5: 3},
    )
    assert len(modules) == 2
    drawer_module = next(module for module in modules if module.drawers)
    glass_module = next(module for module in modules if module.has_glass)
    assert drawer_module.drawers == {"count": 3}
    assert drawer_module.facades == {"count": 0, "type": "none"}
    assert drawer_module.children[0]["source_index"] == 5
    assert glass_module.has_glass is True
    assert glass_module.children[0]["source_index"] == 9


def test_main_pipeline_and_reprocess_produce_same_modules():
    raw = _raw()
    heights = {"lower": 820, "upper": 720, "penal": 2470}
    analyzer = GeminiImageAnalyzer()
    modules, _reconstruction, row_heights = (
        analyzer._reconstruct_modules_from_observation(
            raw, 4600, heights, "Кухня"
        )
    )
    direct = reprocess_observation(
        raw,
        width_mm=4600,
        height_mm=None,
        depth_mm=None,
        row_heights=row_heights,
        zone_type="Кухня",
        depth_required=False,
    )
    assert [module_to_dict(module) for module in modules] == direct["modules"]
    # Ширины считаются по общему ряду (низ + пенал), а не только по низу.
    assert [module.width for module in modules] == [722, 610, 998, 665, 887, 720]


def test_reconstruction_cache_is_versioned(tmp_path, monkeypatch):
    monkeypatch.setattr(recognition_cache, "RECONSTRUCTION_CACHE_DIR", tmp_path)
    raw = {"facades": [{"bbox_x_pct": 1}]}
    result = {"status": "ready", "modules": []}
    path = recognition_cache.save_reconstruction(raw, result, {"width": 1000})
    assert path.is_file()
    loaded = recognition_cache.load_reconstruction(raw, {"width": 1000})
    assert loaded == result
    # Другая версия реконструкции — отдельный ключ и промах для старой записи.
    assert recognition_cache.load_reconstruction(
        raw, {"width": 1000}, version="other-version"
    ) is None
    other = recognition_cache.save_reconstruction(
        raw, {"status": "new"}, {"width": 1000}, version="other-version"
    )
    assert other != path


def test_cache_record_records_reconstruction_version(tmp_path, monkeypatch):
    monkeypatch.setattr(recognition_cache, "CACHE_DIR", tmp_path)
    image = tmp_path / "img.jpg"
    image.write_bytes(b"image")
    recognition_cache.save(
        image, "P", {"modules": []}, approved=False, attempts=1,
        raw={"facades": []},
    )
    loaded = recognition_cache.load(image, "P")
    assert loaded["reconstruction_version"] == (
        recognition_cache.RECONSTRUCTION_VERSION
    )


def test_synthetic_vitrine_split_is_proposed_not_recognized():
    raw = {
        "zone_type": "Кухня",
        "facades": [{
            "zone": "upper", "kind": "glass",
            "bbox_x_pct": 10, "bbox_y_pct": 10,
            "bbox_w_pct": 50, "bbox_h_pct": 30,
        }],
        "has_glass_facades": [1],
    }
    result = reprocess_observation(
        raw,
        width_mm=1200,
        height_mm=None,
        depth_mm=350,
        row_heights={"upper": 720},
    )
    assert result["status"] == "ready"
    module = result["modules"][0]
    assert module["facades"] == {"count": 2, "type": "glass"}
    assert module["origin"] == "proposed"
    assert all(child["origin"] == "proposed" for child in module["children"])
    assert all(child["synthetic"] for child in module["children"])
    provenance = result["provenance"]
    # Синтетическое разделение не засчитывается как успех распознавания.
    assert provenance["recognized"]["doors"] == 0
    assert provenance["proposed"]["doors"] == 2
    assert provenance["synthetic"] == 2


def test_manager_row_override_marks_module_confirmed_but_not_children():
    raw = _raw()
    result = reprocess_observation(
        raw,
        width_mm=4600,
        height_mm=2470,
        depth_mm=600,
        row_overrides={"C1": {"type": "lower_sink"}},
    )
    module = result["modules"][0]
    assert module["origin"] == "confirmed"
    assert module["type"] == "lower_sink"
    assert all(child["origin"] == "recognized" for child in module["children"])
    assert result["provenance"]["modules"]["confirmed"] == 1
