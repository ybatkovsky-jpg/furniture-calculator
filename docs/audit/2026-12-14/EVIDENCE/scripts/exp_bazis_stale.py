"""G/7.7: оркестратор БАЗИС — игнорирование кода возврата и чужого MODEL_COST."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import scripts.acceptance_orchestrator as orch

td = Path(tempfile.mkdtemp())
base = td / "REAL-KITCHEN-02"
gw = td / "gateway"
for p in (base, base / "experiment", gw / "output", gw / "inbox", gw / "outbox"):
    p.mkdir(parents=True, exist_ok=True)

# Подтверждённая структура: ширина 650 (а библиотечный модуль — 600).
(base / "experiment" / "CONFIRMED_STRUCTURE.json").write_text(json.dumps({
    "modules": [
        {"type": "lower_base", "library_width_mm": 650, "confirmed_width_mm": 650},
        {"type": "unknown_special", "library_width_mm": 400},
    ]
}, ensure_ascii=False), encoding="utf-8")

lib = gw / "module_door.b3d"
lib.write_text("fake", encoding="utf-8")

# «Старый» MODEL_COST от предыдущего задания (чужая модель).
(base / "MODEL_COST.json").write_text(json.dumps({
    "objects": 37, "by_kind": {"LDSP": 20, "FACADE": 4}, "sheets": 4,
    "hardware_cost": 12345, "edge_m": 50, "cost_default_30": 999999,
    "note": "stale result from another job",
}, ensure_ascii=False), encoding="utf-8")

orch.BASE = base
orch.GATEWAY = gw
orch.CONFIRMED = base / "experiment" / "CONFIRMED_STRUCTURE.json"
orch.TREE = td / "confirmed_kitchen.json"
orch.LIB = {"lower_base": lib}

job = "fixed-job-id"


class FakeUUID:
    hex = job

    def __str__(self) -> str:
        return job


with mock.patch.object(orch.uuid, "uuid4", return_value=FakeUUID()), \
     mock.patch.object(orch.time, "sleep", return_value=None), \
     mock.patch.object(orch.subprocess, "run") as run:
    run.return_value = mock.Mock(returncode=1, stdout="", stderr="python traceback")
    # outbox появляется сразу, хотя «БАЗИС» якобы упал
    (gw / "outbox" / f"{job}.json").write_text(json.dumps({"objects": []}), encoding="utf-8")
    code = orch.main()

print("exit code:", code)
result = json.loads((base / "ACCEPTANCE_RESULT.json").read_text(encoding="utf-8"))
print("status:", result["status"])
print("missing:", result["missing"])
print("модель:", result["model"], "objects:", result["objects"], "sheets:", result["sheets"])
print("pipeline returncode проигнорирован:", result["status"] == "ready_for_review")
print()
print("payload задания (что ушло в БАЗИС):")
print((gw / "inbox" / f"{job}.json").read_text(encoding="utf-8"))
print()
print("подтверждённые ширины 650 и неизвестный тип в payload отсутствуют:")
payload = json.loads((gw / "inbox" / f"{job}.json").read_text(encoding="utf-8"))
print("  modules:", payload["modules"])
