"""Изолированный запуск БАЗИС и предварительного расчёта (BAZ-01)."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = Path(os.environ.get("BAZIS_ACCEPTANCE_DIR", r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02")).resolve()
GATEWAY = Path(os.environ.get("BAZIS_GATEWAY_ROOT", r"C:\Users\Public\BazisGateway")).resolve()
LIBRARY_ROOT = Path(os.environ.get("BAZIS_LIBRARY_ROOT", r"D:\BazisMebel"))
INDEX = ROOT / "docs" / "bazis" / "B3D_INDEX.csv"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.bazis_module_selector import PREFIX, SelectionError, kind, select_module  # noqa: E402
from app.services.bazis_tree_import import tree_to_spec  # noqa: E402

CONFIRMED = Path(os.environ.get("BAZIS_CONFIRMED_STRUCTURE", str(BASE / "experiment" / "CONFIRMED_STRUCTURE.json"))).resolve()


def _write_json(path: Path, data: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("ожидался JSON-объект")
    return data



# A one-millimetre tolerance is an initial geometry check, not a machining
# tolerance. The technologist must accept the dimension convention separately.
GEOMETRY_TOLERANCE_MM = 1.0


def _positive_dimension(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("dimension must be a number")
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("dimension must be finite and positive")
    return value


def _expected_dimensions(module: dict) -> dict:
    # The manager's current UI stores its requested width in library_width_mm.
    # This is NOT a measurement of the actual library file.
    keys = {
        "width": ("confirmed_width_mm", "width_mm", "library_width_mm"),
        "height": ("confirmed_height_mm", "height_mm"),
        "depth": ("confirmed_depth_mm", "depth_mm"),
    }
    return {
        axis: _positive_dimension(next((module[key] for key in aliases if key in module), None))
        for axis, aliases in keys.items()
    }


def _validate_geometry(modules: list[dict], data: dict) -> list[dict]:
    if data.get("geometry_contract") != 1:
        raise ValueError("geometry contract unavailable")
    records = data.get("modules")
    if not isinstance(records, list) or len(records) != len(modules):
        raise ValueError("module count mismatch")
    seen = set()
    comparisons = []
    for record in records:
        index = record.get("request_index")
        if type(index) is not int or index in seen or not 0 <= index < len(modules):
            raise ValueError("module identity mismatch")
        seen.add(index)
        bounds = record.get("bounds_mm")
        if not isinstance(bounds, dict):
            raise ValueError("missing measured bounds")
        lo, hi = bounds.get("min"), bounds.get("max")
        if not isinstance(lo, list) or not isinstance(hi, list) or len(lo) != 3 or len(hi) != 3:
            raise ValueError("invalid measured bounds")
        for value in lo + hi:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("non-finite measured bounds")
        measured = dict(zip(("width", "height", "depth"),
                            (_positive_dimension(b - a) for a, b in zip(lo, hi))))
        expected = modules[index]["expected_mm"]
        delta = {axis: round(measured[axis] - expected[axis], 6) for axis in expected}
        comparisons.append({"request_index": index, "expected_mm": expected,
                            "measured_mm": measured, "delta_mm": delta,
                            "matches": all(abs(measured[axis] - expected[axis]) <= GEOMETRY_TOLERANCE_MM
                                           for axis in expected)})
    return comparisons


def main() -> int:
    job = uuid.uuid4().hex
    work = (BASE / "jobs" / job).resolve()
    work.mkdir(parents=True, exist_ok=False)
    model = (GATEWAY / "output" / f"orchestrated_{job}.b3d").resolve()
    tree = work / "MODEL_TREE.json"
    result_path = work / "ACCEPTANCE_RESULT.json"

    def finish(status: str, code: int, **fields) -> int:
        result = {"job_id": job, "status": status, "can_issue_kp": False,
                  "result_path": str(result_path), **fields}
        _write_json(result_path, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code

    try:
        structure = _read_json(CONFIRMED)
        modules = []
        x = 0
        selections = []
        for index, module in enumerate(structure["modules"]):
            if kind(module.get("type", "")) not in PREFIX:
                return finish("error", 1, error="unsupported_or_missing_module")
            y = 1500 if module.get("type") == "upper_base" else 0
            try:
                expected = _expected_dimensions(module)
            except ValueError:
                return finish("error", 1, error="invalid_confirmed_dimensions")
            try:
                selected = select_module(module, expected, index=INDEX,
                    manifest=GATEWAY / "reviewed_modules.json",
                    roots={"library": LIBRARY_ROOT, "gateway": GATEWAY},
                    staging=GATEWAY / "temp" / "job_inputs" / job / f"module_{index}.b3d")
            except SelectionError as exc:
                return finish("error", 1, error=exc.code, module_index=index,
                              candidates=exc.candidates)
            selections.append(selected)
            modules.append({"path": selected["path"], "x": x, "y": y, "z": 0,
                            "expected_mm": expected})
            x += expected["width"]
        if not modules:
            return finish("error", 1, error="no_modules")
        for folder in (GATEWAY / "inbox", GATEWAY / "outbox", model.parent):
            folder.mkdir(parents=True, exist_ok=True)
        out = GATEWAY / "outbox" / f"{job}.json"
        inbox = GATEWAY / "inbox" / f"{job}.json"
        if out.exists() or inbox.exists() or model.exists():
            return finish("error", 1, error="job_artifact_already_exists")
        _write_json(work / "CONFIRMED_STRUCTURE.json", structure)
        _write_json(work / "SELECTED_MODULES.json", {"job_id": job, "modules": selections})
        payload = {"job_id": job, "operation": "build_tree", "modules": modules,
                   "save_to": str(model), "geometry_contract": 1}
        _write_json(inbox, payload)
        for _ in range(300):
            if out.exists():
                break
            time.sleep(1)
        if not out.exists():
            return finish("error", 1, error="gateway_timeout")
        data = None
        for _ in range(20):
            try:
                data = _read_json(out)
                break
            except (UnicodeDecodeError, ValueError):
                time.sleep(2)
        if data is None:
            return finish("error", 1, error="invalid_gateway_output")
        if data.get("status") != "success":
            return finish("error", 1, error="gateway_failed")
        # The strict geometry contract requires an explicit matching job ID.
        if data.get("job_id") != job:
            return finish("error", 1, error="gateway_job_mismatch")
        if not model.is_file() or model.stat().st_size == 0:
            return finish("error", 1, error="model_missing")
        if not isinstance(data.get("panels"), list) or not data["panels"]:
            return finish("error", 1, error="empty_model_tree")
        _write_json(tree, data)
        try:
            geometry = _validate_geometry(modules, data)
        except (ValueError, TypeError, AttributeError) as exc:
            return finish("error", 1, error="geometry_unverified", reason=str(exc))
        if not all(row["matches"] for row in geometry):
            return finish("error", 1, error="module_dimension_mismatch", geometry=geometry)
        spec = tree_to_spec(data)
        spec_path = work / "BAZIS_SPEC.json"
        _write_json(spec_path, {**spec.as_dict(), "job_id": job, "model_file": str(model)})
        env = os.environ.copy()
        env.update(MODEL_PATH=str(tree), MODEL_OUTPUT_DIR=str(work),
                   MODEL_JOB_ID=job, MODEL_FILE=str(model))
        # Disallow an unrelated inherited manual edge override for a new job.
        env.pop("EDGE_M", None)
        run = subprocess.run([sys.executable, "scripts/model_pipeline.py"], cwd=ROOT,
                             env=env, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", check=False, timeout=300)
        if run.returncode != 0:
            return finish("error", 1, error="pipeline_failed", returncode=run.returncode)
        cost_path = work / "MODEL_COST.json"
        if not cost_path.is_file() or not (work / "MODEL_SPEC.csv").is_file():
            return finish("error", 1, error="pipeline_artifacts_missing")
        cost = _read_json(cost_path)
        if cost.get("job_id") != job or Path(str(cost.get("model", ""))).resolve() != tree:
            return finish("error", 1, error="pipeline_job_mismatch")
        if Path(str(cost.get("model_file", ""))).resolve() != model:
            return finish("error", 1, error="pipeline_model_mismatch")
        if cost.get("objects") != len(data["panels"]):
            return finish("error", 1, error="pipeline_object_count_mismatch")
        # The adapter returns only a partial procurement amount, never a client price.
        if cost.get("complete") is not False or cost.get("can_issue_kp") is not False:
            return finish("error", 1, error="invalid_procurement_status")
        return finish("preliminary", 0, modules=len(modules), objects=cost.get("objects"),
                      known_purchase_cost_rub=cost.get("known_purchase_cost_rub"),
                      price_version=cost.get("price_version"),
                      missing=["полная технологическая спецификация не подтверждена"],
                      model=str(model), cost_path=str(cost_path), geometry=geometry,
                      specification_path=str(spec_path), specification_complete=spec.complete,
                      specification_warning_count=len(spec.warnings))
    except subprocess.TimeoutExpired:
        return finish("error", 1, error="pipeline_timeout")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return finish("error", 1, error="invalid_or_unavailable_job_data",
                      exception_type=type(exc).__name__)


if __name__ == "__main__":
    raise SystemExit(main())
