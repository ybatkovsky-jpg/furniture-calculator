"""Привести толщину библиотечных панелей к закупочным материалам.

Все восемь B3D пересобираются в ``*_v6.b3d``:

* ЛДВП 4 мм → ЛДВП 3 мм (закупочная позиция ХДФ CAT-00305, 3 мм);
* Фасад 19 мм (L1) → Фасад 18 мм (закупочная EVOGLOSS 18 мм CAT-00306).

Геометрия панелей и материал перестраиваются в БАЗИС; старые версии
``*_v1.b3d`` / ``L3_v5.b3d`` / ``U3_v4.b3d`` не перезаписываются.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.bazis_script_runner import run_script

LIBRARY = ROOT / "docs" / "bazis" / "working_library"
OUTPUT_DIR = Path("C:/Users/Public/BazisAcceptanceGateway/output")
REPORT_PATH = LIBRARY / "THICKNESS_REBUILD_2026-12-15.json"
MODULES = ("L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1")
INPUT_FILES = {
    "L1": "L1_v1.b3d", "L2": "L2_v1.b3d", "L3": "L3_v5.b3d",
    "L4": "L4_v1.b3d", "U1": "U1_v1.b3d", "U2": "U2_v1.b3d",
    "U3": "U3_v4.b3d", "T1": "T1_v1.b3d",
}


def script() -> str:
    outputs = {
        module: str(OUTPUT_DIR / f"{module}_v6.b3d").replace("\\", "/")
        for module in MODULES
    }
    body = r"""
function walkPanels(o, out) {
  var t = null; try { t = o.Thickness; } catch (e) {}
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (t !== null && t !== undefined) { out.push(o); return; }
  for (var i = 0; i < n; i++) { try { walkPanels(o.Objects[i], out); } catch (e) {} }
}
try {
  var outputs = OUTPUTS;
  result.modules = {};
  for (var mid in INPUTS) {
    LoadModel(INPUTS[mid]);
    var panels = [];
    walkPanels(Model, panels);
    var changed = [];
    for (var i = 0; i < panels.length; i++) {
      var p = panels[i];
      var material = String(p.MaterialName);
      var before = {name:String(p.Name), material:material, t:p.Thickness};
      if (material.indexOf("LDVP/04") >= 0 || material.indexOf("\u041b\u0414\u0412\u041f 04") >= 0) {
        p.MaterialName = "\u041b\u0414\u0412\u041f 03\u043c\u043c\rLDVP/03";
        p.Thickness = 3;
        p.Build();
        changed.push({before:before, after:{material:String(p.MaterialName), t:p.Thickness}});
      } else if (material.indexOf("F/19") >= 0 || material.indexOf("\u0424\u0430\u0441\u0430\u0434 19") >= 0) {
        p.MaterialName = "\u0424\u0430\u0441\u0430\u0434 18\u043c\u043c\rF/18";
        p.Thickness = 18;
        p.Build();
        changed.push({before:before, after:{material:String(p.MaterialName), t:p.Thickness}});
      }
    }
    SaveModel(outputs[mid]);
    LoadModel(outputs[mid]);
    var checked = [];
    walkPanels(Model, checked);
    var bad = [];
    for (var i = 0; i < checked.length; i++) {
      var m = String(checked[i].MaterialName);
      if (m.indexOf("LDVP/04") >= 0 || m.indexOf("F/19") >= 0) {
        bad.push(String(checked[i].Name) + ": " + m);
      }
    }
    result.modules[mid] = {
      panels: checked.length, changed: changed.length,
      remainingOldMaterials: bad, changes: changed
    };
  }
  result.status = "success";
} catch (e) {
  result.status = "error";
  result.error = String(e);
}
"""
    body = body.replace("OUTPUTS", json.dumps(outputs, ensure_ascii=True))
    return body


def main() -> int:
    inputs = {
        module: str((LIBRARY / "b3d" / INPUT_FILES[module]).resolve())
        for module in MODULES
    }
    result = run_script(
        script(), inputs=inputs, timeout=600, label="thickness_v6"
    )
    if result.get("status") != "success":
        raise RuntimeError(result.get("error") or "BASIS rebuild failed")
    copied = {}
    for module in MODULES:
        source = OUTPUT_DIR / f"{module}_v6.b3d"
        target = LIBRARY / "b3d" / f"{module}_v6.b3d"
        if not source.is_file():
            raise RuntimeError(f"missing output: {source}")
        shutil.copy2(source, target)
        copied[module] = {
            "file": f"b3d/{module}_v6.b3d",
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        }
    result["copied"] = copied
    REPORT_PATH.write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({
        mid: {
            "panels": result["modules"][mid]["panels"],
            "changed": result["modules"][mid]["changed"],
            "remainingOldMaterials": result["modules"][mid]["remainingOldMaterials"],
            "b3d": copied[mid]["file"],
        }
        for mid in MODULES
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
