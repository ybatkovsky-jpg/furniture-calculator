"""Оркестратор после подтверждения менеджером.

Подтверждённая структура -> пакетная сборка БАЗИС -> model pipeline -> гейт КП.
"""

from __future__ import annotations

import json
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
    "lower_base": GATEWAY / "module_door.b3d",
    "tall": GATEWAY / "module_tall.b3d",
    "penal": GATEWAY / "module_tall.b3d",
}
CONFIRMED = BASE / "experiment" / "CONFIRMED_STRUCTURE.json"
TREE = ROOT / "temp" / "confirmed_kitchen.json"


def main() -> int:
    structure = json.loads(CONFIRMED.read_text(encoding="utf-8"))
    modules = []
    x = 0
    for module in structure["modules"]:
        path = LIB.get(module.get("type", ""))
        if not path or not path.exists():
            continue
        y = 1500 if module.get("type") == "upper_base" else 0
        modules.append({"path": str(path), "x": x, "y": y, "z": 0})
        x += int(module.get("library_width_mm") or 600)
    if not modules:
        print(json.dumps({"status": "no_modules"}))
        return 1
    job = str(uuid.uuid4())
    payload = {"operation": "build_tree", "modules": modules,
               "save_to": str(GATEWAY / "output" / "orchestrated_kitchen.b3d")}
    (GATEWAY / "inbox" / f"{job}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = GATEWAY / "outbox" / f"{job}.json"
    for _ in range(300):
        if out.exists():
            break
        time.sleep(1)
    if not out.exists():
        print(json.dumps({"status": "timeout"}))
        return 1
    data = None
    for _ in range(20):
        try:
            data = json.loads(out.read_text(encoding="utf-8-sig"))
            break
        except (UnicodeDecodeError, json.JSONDecodeError):
            time.sleep(2)
    if data is None:
        print(json.dumps({"status": "invalid_gateway_output"}))
        return 1
    TREE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # Повторно используем существующий конвейер модели, не новый калькулятор.
    run = subprocess.run([sys.executable, "scripts/model_pipeline.py"], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    cost = json.loads((BASE / "MODEL_COST.json").read_text(encoding="utf-8"))
    missing = []
    if not cost.get("objects"):
        missing.append("нет объектов модели")
    if cost.get("by_kind", {}).get("PROFILE", 0) and not cost.get("hardware_cost"):
        missing.append("профиль/фурнитура без цены")
    # Никакого фиксированного порога 60: проверяем роли деталей и обязательные данные.
    kinds = cost.get("by_kind") or {}
    if not kinds.get("LDSP"):
        missing.append("нет листовых деталей")
    if not kinds.get("FACADE"):
        missing.append("нет фасадов")
    if not cost.get("hardware_cost"):
        missing.append("фурнитура отсутствует/без цены")
    if not cost.get("edge_m"):
        missing.append("кромка не рассчитана")
    if not cost.get("objects"):
        missing.append("модель пуста")
    status = "preliminary" if missing else "ready_for_review"
    result = {"status": status, "modules": len(modules), "objects": cost.get("objects"),
              "sheets": cost.get("sheets"), "cost_30": cost.get("cost_default_30"),
              "missing": missing, "model": "orchestrated_kitchen.b3d",
              "pipeline_stdout": run.stdout[-1000:]}
    (BASE / "ACCEPTANCE_RESULT.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
