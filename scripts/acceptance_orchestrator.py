"""Изолированный запуск БАЗИС и предварительного расчёта (BAZ-01)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02")
GATEWAY = Path(r"C:\Users\Public\BazisGateway")
LIB = {
    "upper_base": GATEWAY / "output" / "upper_1130_ascii.b3d",
    "lower_base": GATEWAY / "output" / "module_door.b3d",
    "tall": GATEWAY / "output" / "module_tall.b3d",
    "penal": GATEWAY / "output" / "module_tall.b3d",
}
CONFIRMED = BASE / "experiment" / "CONFIRMED_STRUCTURE.json"


def _write_json(path: Path, data: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("ожидался JSON-объект")
    return data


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
        for module in structure["modules"]:
            path = LIB.get(module.get("type", ""))
            if not path or not path.exists():
                return finish("error", 1, error="unsupported_or_missing_module")
            y = 1500 if module.get("type") == "upper_base" else 0
            modules.append({"path": str(path), "x": x, "y": y, "z": 0})
            x += int(module.get("library_width_mm") or 600)
        if not modules:
            return finish("error", 1, error="no_modules")
        # Do not silently drop unsupported modules. BAZ-02 (dimension validation)
        # remains a separate acceptance task; no production readiness is claimed.
        for folder in (GATEWAY / "inbox", GATEWAY / "outbox", model.parent):
            folder.mkdir(parents=True, exist_ok=True)
        out = GATEWAY / "outbox" / f"{job}.json"
        inbox = GATEWAY / "inbox" / f"{job}.json"
        if out.exists() or inbox.exists() or model.exists():
            return finish("error", 1, error="job_artifact_already_exists")
        _write_json(work / "CONFIRMED_STRUCTURE.json", structure)
        payload = {"job_id": job, "operation": "build_tree", "modules": modules,
                   "save_to": str(model)}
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
        # Legacy gateway contract: outbox is correlated by unique filename.
        # Reject any explicitly mismatched ID. Require a live model artifact too.
        if data.get("job_id") not in (None, job):
            return finish("error", 1, error="gateway_job_mismatch")
        if not model.is_file() or model.stat().st_size == 0:
            return finish("error", 1, error="model_missing")
        if not isinstance(data.get("panels"), list) or not data["panels"]:
            return finish("error", 1, error="empty_model_tree")
        _write_json(tree, data)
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
        # model_pipeline still uses estimates and lacks full hardware verification.
        # BAZ-01 only guarantees that an estimate belongs to this job.
        return finish("preliminary", 0, modules=len(modules), objects=cost.get("objects"),
                      sheets=cost.get("sheets"), cost_30=cost.get("cost_default_30"),
                      missing=["полная технологическая спецификация не подтверждена"],
                      model=str(model), cost_path=str(cost_path))
    except subprocess.TimeoutExpired:
        return finish("error", 1, error="pipeline_timeout")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return finish("error", 1, error="invalid_or_unavailable_job_data",
                      exception_type=type(exc).__name__)


if __name__ == "__main__":
    raise SystemExit(main())
