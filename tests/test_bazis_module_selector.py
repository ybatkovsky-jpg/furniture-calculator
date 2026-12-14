"""Selection and revision checks with temporary, synthetic B3D fixtures."""
import csv
import json
from pathlib import Path

import pytest

from scripts.bazis_module_selector import SelectionError, digest, discover, select_module


@pytest.fixture
def context(tmp_path):
    library = tmp_path / "library"
    library.mkdir()
    source = library / "door.b3d"
    source.write_bytes(b"mock door file")
    manifest = tmp_path / "reviewed.json"
    index = tmp_path / "B3D_INDEX.csv"
    with index.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "name", "level"])
        writer.writeheader()
        for name in ("ШН720х520х600-СН-1Д-мойка-лв", "ШН720х520х500-СН-МВ-2Д",
                     "ШН720х520х600-СН-Ящики-1Д-1ящ-лв", "ШВ1080х300х600-СП8-3БГ"):
            writer.writerow({"path": f"Модули КУХНИ\\КУХНИ Модули\\{name}.b3d",
                             "name": name, "level": "B"})
    target = {"width": 600, "height": 858, "depth": 600}
    request = {"type": "lower_base", "construction_id": "sink_left", "facades": 1,
               "drawers": 0, "hinge_side": "left"}
    row = {"id": "sink600-left", "type": "lower_base", "construction_id": "sink_left",
           "features": {"facades": 1, "drawers": 0, "hinge_side": "left"},
           "root": "library", "path": "door.b3d", "status": "reviewed",
           "sha256": digest(source), "reviewed_by": "fixture", "evidence": "fixture",
           "measured_mm": target.copy()}

    def write(rows):
        manifest.write_text(json.dumps({"schema_version": 1, "modules": rows}))

    write([row])
    kwargs = {"index": index, "manifest": manifest, "roots": {"library": library},
              "staging": tmp_path / "job" / "module.b3d"}
    return request, target, row, write, source, kwargs


def test_exact_reviewed_selection_copies_revision(context):
    request, target, row, _, source, kwargs = context
    result = select_module(request, target, **kwargs)
    assert result["id"] == row["id"]
    assert Path(result["path"]).read_bytes() == source.read_bytes()
    assert result["sha256"] == digest(source)
    source.write_bytes(b"subsequent change")
    assert digest(Path(result["path"])) == row["sha256"]


@pytest.mark.parametrize(("change", "code"), [
    ({"construction_id": "regular_door"}, "no_exact_reviewed_module"),
    ({"construction_id": None}, "construction_not_confirmed"),
    ({"facades": 2}, "no_exact_reviewed_module"),
    ({"drawers": 1}, "no_exact_reviewed_module"),
    ({"hinge_side": "right"}, "no_exact_reviewed_module"),
    ({"facades": True}, "construction_features_not_confirmed"),
])
def test_wrong_construction_never_selected(context, change, code):
    request, target, _, _, _, kwargs = context
    with pytest.raises(SelectionError) as error:
        select_module({**request, **change}, target, **kwargs)
    assert error.value.code == code
    assert not kwargs["staging"].exists()


def test_nominal_dimensions_never_substitute_measured_dimensions(context):
    request, target, _, _, _, kwargs = context
    with pytest.raises(SelectionError) as error:
        select_module(request, {**target, "height": 720, "depth": 520}, **kwargs)
    assert error.value.code == "no_exact_reviewed_module"
    assert error.value.candidates[0]["nominal_mm"] == {"width": 600, "height": 720, "depth": 520}
    assert error.value.candidates[0]["status"] == "unverified_candidate"
    assert not kwargs["staging"].exists()


def test_unreviewed_candidate_never_selected(context):
    request, target, row, write, _, kwargs = context
    write([{**row, "status": "candidate"}])
    with pytest.raises(SelectionError, match="no_exact_reviewed_module"):
        select_module(request, target, **kwargs)


def test_ambiguous_models_require_explicit_id(context):
    request, target, row, write, _, kwargs = context
    write([row, {**row, "id": "second"}])
    with pytest.raises(SelectionError, match="ambiguous_reviewed_module"):
        select_module(request, target, **kwargs)
    assert select_module({**request, "bazis_module_id": "second"}, target, **kwargs)["id"] == "second"


def test_duplicate_manifest_ids_rejected(context):
    request, target, row, write, _, kwargs = context
    write([row, row])
    with pytest.raises(SelectionError, match="invalid_reviewed_library"):
        select_module(request, target, **kwargs)


def test_modified_file_rejected(context):
    request, target, _, _, source, kwargs = context
    source.write_bytes(b"changed revision")
    with pytest.raises(SelectionError, match="reviewed_module_revision_mismatch"):
        select_module(request, target, **kwargs)


@pytest.mark.parametrize("path", ["../outside.b3d", r"C:\outside.b3d", "door.b3d:stream", "door.txt"])
def test_unsafe_path_rejected(context, path):
    request, target, row, write, _, kwargs = context
    write([{**row, "path": path}])
    with pytest.raises(SelectionError, match="invalid_reviewed_module_path"):
        select_module(request, target, **kwargs)


def test_missing_manifest_only_returns_hints(context):
    request, target, _, _, _, kwargs = context
    kwargs["manifest"].unlink()
    with pytest.raises(SelectionError, match="no_reviewed_library") as error:
        select_module(request, target, **kwargs)
    assert error.value.candidates
    assert not kwargs["staging"].exists()


def test_discover_drawer_and_upper_by_prefix(context):
    _, target, _, _, _, kwargs = context
    assert len(discover(kwargs["index"], "drawer_base", target)) == 1
    assert len(discover(kwargs["index"], "upper_base", target)) == 1
