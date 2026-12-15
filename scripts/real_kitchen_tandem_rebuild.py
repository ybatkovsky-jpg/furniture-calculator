"""Перестроить L3 под фактический монтаж четырёх ящиков Blum TANDEM 500.

Скрипт запускает БАЗИС-Мебельщик (2022.12) через локальный runner, заменяет
16 панелей коробов на геометрию по документации 560H (длина ящика 490,
дно утоплено на 13 мм, нижний ящик 14,5 мм от дна корпуса) и добавляет
штатные монтажные отверстия:

* Ø5 в боковинах корпуса на 37/69/261 мм от переднего торца ящика;
* Ø6×10 в задних стенках ящиков для задних крюков.

Результат копируется в ``docs/bazis/working_library/b3d/L3_v5.b3d``.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_tandem import TANDEM_560H_NL500
from scripts.bazis_script_runner import run_script

LIBRARY = ROOT / "docs" / "bazis" / "working_library"
SOURCE_B3D = LIBRARY / "b3d" / "L3_v3.b3d"
TARGET_B3D = LIBRARY / "b3d" / "L3_v5.b3d"
REPORT_PATH = LIBRARY / "TANDEM_500_REBUILD_2026-12-15.json"
OUTPUT_NAME = "L3_v5.b3d"

# Геометрия корпуса L3 после предыдущего исправления глубины (550 → 560).
CABINET_BOTTOM_Y = 116.0
CABINET_TOP_Y = 804.0
CABINET_LEFT_X = 16.0
CABINET_RIGHT_X = 584.0
CABINET_FRONT_Z = 560.0
BACK_PANEL_FRONT_Z = 20.0

BODY_SIDE_LEFT_X = 21.0
BODY_SIDE_RIGHT_X = 563.0
BOX_SIDE_THICKNESS = 16.0
BOX_SIDE_HEIGHT = 120.0
BOX_REAR_Z = 70.0
BOX_FRONT_Z = 560.0
BOX_INNER_LEFT_X = 37.0
BOX_INNER_RIGHT_X = 563.0
BASE_RECESS = 13.0
LOWEST_SIDE_Y = CABINET_BOTTOM_Y + 14.5
BOX_STEP_Y = 180.0


def build_script() -> str:
    spec = TANDEM_560H_NL500
    body = r"""
function walkPanels(o, out) {
  var t = null; try { t = o.Thickness; } catch (e) {}
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (t !== null && t !== undefined) { out.push(o); return; }
  for (var i = 0; i < n; i++) { try { walkPanels(o.Objects[i], out); } catch (e) {} }
}
function bounds(p) {
  return {min:[p.GabMin.x,p.GabMin.y,p.GabMin.z],
          max:[p.GabMax.x,p.GabMax.y,p.GabMax.z]};
}
function addPanel(owner, p, name, material, thickness) {
  p.Name = name;
  try { p.MaterialName = material; } catch (e) {}
  try { p.Thickness = thickness; } catch (e) {}
  try { p.Build(); } catch (e) {}
  owner.Add(p);
  return p;
}
function addTandemHole(owner, template, desired, dirVec, diameter, depth, mode, name) {
  var c = AddCopy(template);
  var h = c.Holes[0];
  h.Diameter = diameter;
  h.Depth = depth;
  try { h.DrillMode = mode; } catch (e) {}
  var g0 = c.ToGlobal(h.Position);
  var ox = 0, oy = 0, oz = 0;
  try { ox = owner.PositionX || 0; oy = owner.PositionY || 0; oz = owner.PositionZ || 0; } catch (e) {}
  // DrillHoles/MakeFromHoles rebuild the fastener in owner coordinates.
  // In this B3D the owner has a (0, 100, 0) translation; compensate it.
  var req = NewVector(desired.x - ox, desired.y - oy, desired.z - oz);
  c.TranslateGCS(NewVector(req.x - g0.x, req.y - g0.y, req.z - g0.z));
  h.Direction = c.NToObject(dirVec);
  c.Name = name;
  owner.Add(c);
  c.DrillHoles(owner);
  c.MakeFromHoles();
  try { c.Holes[0].Depth = depth; } catch (e) {}
  try { h.Depth = depth; } catch (e) {}
  return {name:String(c.Name), global:[c.ToGlobal(h.Position).x,c.ToGlobal(h.Position).y,c.ToGlobal(h.Position).z],
          diameter:h.Diameter, depth:h.Depth};
}
try {
  LoadModel(INPUTS["l3"]);
  var panels = [];
  walkPanels(Model, panels);
  result.sourcePanels = panels.length;
  var owner = panels[0].Owner;
  result.ownerName = String(owner.Name);
  result.ownerPosition = [owner.PositionX, owner.PositionY, owner.PositionZ];
  var ownerX = owner.PositionX || 0;
  var ownerY = owner.PositionY || 0;
  var ownerZ = owner.PositionZ || 0;
  // Template: existing fastener with one hole.
  var leftBody = null;
  for (var i = 0; i < panels.length; i++) {
    if (String(panels[i].Name) === "\u0428\u041d \u0411\u043e\u043a \u043b\u0432") {
      leftBody = panels[i]; break;
    }
  }
  if (!leftBody) throw new Error("left body side not found");
  var template = null;
  var fs = leftBody.FindConnectedFasteners();
  for (var i = 0; i < fs.length; i++) {
    if (fs[i].Holes.Count === 1) { template = fs[i]; break; }
  }
  if (!template) throw new Error("single-hole fastener template not found");
  result.template = String(template.Name);

  // Remove old 16 drawer box panels.
  var oldBoxes = [];
  for (var i = 0; i < panels.length; i++) {
    if (String(panels[i].Name).indexOf("\u041a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430 \u041d120") >= 0) {
      oldBoxes.push(panels[i]);
    }
  }
  result.removedBoxPanels = oldBoxes.length;
  for (var i = 0; i < oldBoxes.length; i++) { DeleteObject(oldBoxes[i]); }

  var material = "\u041b\u0414\u0421\u041f 16\u043c\u043c\rLDSP/16";
  var created = [];
  var holesAdded = [];
  for (var i = 0; i < 4; i++) {
    var lower = LOWEST_SIDE_Y + i * BOX_STEP_Y;
    var upper = lower + BOX_SIDE_HEIGHT;
    var baseUnderside = lower + BASE_RECESS;
    var left = addPanel(owner, AddVertPanel(BOX_REAR_Z - ownerZ, lower - ownerY, BOX_FRONT_Z - ownerZ, upper - ownerY, BODY_SIDE_LEFT_X - ownerX),
      "\u041a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430 \u041d120 \u2014 \u0431\u043e\u043a\u043e\u0432\u0438\u043d\u0430", material, BOX_SIDE_THICKNESS);
    var right = addPanel(owner, AddVertPanel(BOX_REAR_Z - ownerZ, lower - ownerY, BOX_FRONT_Z - ownerZ, upper - ownerY, BODY_SIDE_RIGHT_X - ownerX),
      "\u041a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430 \u041d120 \u2014 \u0431\u043e\u043a\u043e\u0432\u0438\u043d\u0430", material, BOX_SIDE_THICKNESS);
    var bottom = addPanel(owner, AddHorizPanel(BOX_INNER_LEFT_X - ownerX, BOX_REAR_Z + 16 - ownerZ, BOX_INNER_RIGHT_X - ownerX, BOX_FRONT_Z - ownerZ, baseUnderside - ownerY),
      "\u041a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430 \u041d120 \u2014 \u0434\u043d\u043e", material, BOX_SIDE_THICKNESS);
    var back = addPanel(owner, AddFrontPanel(BOX_INNER_LEFT_X - ownerX, lower - ownerY, BOX_INNER_RIGHT_X - ownerX, upper - ownerY, BOX_REAR_Z - ownerZ),
      "\u041a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430 \u041d120 \u2014 back", material, BOX_SIDE_THICKNESS);
    created.push({lower:lower, upper:upper, baseUnderside:baseUnderside,
      boxes:[bounds(left), bounds(right), bounds(bottom), bounds(back)]});
    var fixingY = baseUnderside + 9.5;
    var offsets = [37, 69, 261];
    for (var j = 0; j < offsets.length; j++) {
      var z = BOX_FRONT_Z - offsets[j];
      holesAdded.push(addTandemHole(owner, template,
        NewVector(CABINET_LEFT_X, fixingY, z), NewVector(-1, 0, 0), 5, 16, 1,
        "TANDEM 500 \u2014 \u043e\u0442\u0432\u0435\u0440\u0441\u0442\u0438\u0435 \u0431\u043e\u043a\u043e\u0432\u0438\u043d\u044b"));
      holesAdded.push(addTandemHole(owner, template,
        NewVector(CABINET_RIGHT_X, fixingY, z), NewVector(1, 0, 0), 5, 16, 1,
        "TANDEM 500 \u2014 \u043e\u0442\u0432\u0435\u0440\u0441\u0442\u0438\u0435 \u0431\u043e\u043a\u043e\u0432\u0438\u043d\u044b"));
    }
    holesAdded.push(addTandemHole(owner, template,
      NewVector(BOX_INNER_LEFT_X + 7, lower + 11, BOX_REAR_Z), NewVector(0, 0, 1), 6, 10, 2,
      "TANDEM 500 \u2014 \u043e\u0442\u0432\u0435\u0440\u0441\u0442\u0438\u0435 \u0437\u0430\u0434\u043d\u0435\u0439 \u0441\u0442\u0435\u043d\u043a\u0438"));
    holesAdded.push(addTandemHole(owner, template,
      NewVector(BOX_INNER_RIGHT_X - 7, lower + 11, BOX_REAR_Z), NewVector(0, 0, 1), 6, 10, 2,
      "TANDEM 500 \u2014 \u043e\u0442\u0432\u0435\u0440\u0441\u0442\u0438\u0435 \u0437\u0430\u0434\u043d\u0435\u0439 \u0441\u0442\u0435\u043d\u043a\u0438"));
  }
  result.created = created;
  result.holesAdded = holesAdded.length;
  result.holesSample = holesAdded.slice(0, 4);
  result.savedPath = OUTPUT_PATH;
  SaveModel(OUTPUT_PATH);
  result.saved = true;
  LoadModel(OUTPUT_PATH);
  var checked = [];
  walkPanels(Model, checked);
  result.reloadedPanels = checked.length;
  var boxCount = 0, boxes = [];
  for (var i = 0; i < checked.length; i++) {
    if (String(checked[i].Name).indexOf("\u041a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430 \u041d120") >= 0) {
      boxCount++;
      boxes.push({name:String(checked[i].Name), bounds:bounds(checked[i])});
    }
  }
  result.reloadedBoxPanels = boxCount;
  result.reloadedBoxes = boxes;
  // Check holes on the left cabinet side and drawer back panel.
  var reloadedLeft = null, reloadedBack = null;
  for (var i = 0; i < checked.length; i++) {
    if (String(checked[i].Name) === "\u0428\u041d \u0411\u043e\u043a \u043b\u0432") reloadedLeft = checked[i];
    if (String(checked[i].Name).indexOf("back") >= 0
        && String(checked[i].Name).indexOf("\u041a\u043e\u0440\u043e\u0431") >= 0 && !reloadedBack) {
      reloadedBack = checked[i];
    }
  }
  function holeList(panel) {
    var out = [];
    if (!panel) return out;
    var ffs = panel.FindConnectedFasteners();
    for (var i = 0; i < ffs.length; i++) {
      var ff = ffs[i];
      for (var j = 0; j < ff.Holes.Count; j++) {
        var hh = ff.Holes[j];
        var gg = ff.ToGlobal(hh.Position);
        out.push({fastener:String(ff.Name), d:hh.Diameter, depth:hh.Depth,
          g:[gg.x,gg.y,gg.z]});
      }
    }
    return out;
  }
  result.reloadedLeftHoles = holeList(reloadedLeft).filter(function(h){return h.fastener.indexOf("TANDEM")>=0;});
  result.reloadedBackHoles = holeList(reloadedBack).filter(function(h){return h.fastener.indexOf("TANDEM")>=0;});
  result.status = "success";
} catch (e) {
  result.status = "error";
  result.error = String(e);
}
"""
    body = body.replace("LOWEST_SIDE_Y", repr(LOWEST_SIDE_Y))
    body = body.replace("BOX_STEP_Y", repr(BOX_STEP_Y))
    body = body.replace("BOX_REAR_Z", repr(BOX_REAR_Z))
    body = body.replace("BOX_FRONT_Z", repr(BOX_FRONT_Z))
    body = body.replace("BOX_SIDE_HEIGHT", repr(BOX_SIDE_HEIGHT))
    body = body.replace("BOX_SIDE_THICKNESS", repr(BOX_SIDE_THICKNESS))
    body = body.replace("BASE_RECESS", repr(BASE_RECESS))
    body = body.replace("CABINET_LEFT_X", repr(CABINET_LEFT_X))
    body = body.replace("CABINET_RIGHT_X", repr(CABINET_RIGHT_X))
    body = body.replace("BODY_SIDE_LEFT_X", repr(BODY_SIDE_LEFT_X))
    body = body.replace("BODY_SIDE_RIGHT_X", repr(BODY_SIDE_RIGHT_X))
    body = body.replace("BOX_INNER_LEFT_X", repr(BOX_INNER_LEFT_X))
    body = body.replace("BOX_INNER_RIGHT_X", repr(BOX_INNER_RIGHT_X))
    body = body.replace("OUTPUT_PATH", json.dumps(
        f"C:/Users/Public/BazisAcceptanceGateway/output/{OUTPUT_NAME}"
    ))
    return body


def main() -> int:
    script = build_script()
    result = run_script(
        script,
        inputs={"l3": str(SOURCE_B3D.resolve())},
        timeout=420,
        label="l3_tandem_500",
    )
    if result.get("status") != "success":
        raise RuntimeError(result.get("error") or "BASIS rebuild failed")
    output = Path("C:/Users/Public/BazisAcceptanceGateway/output") / OUTPUT_NAME
    if not output.is_file():
        raise RuntimeError(f"BASIS output not found: {output}")
    shutil.copy2(output, TARGET_B3D)
    result["source"] = str(SOURCE_B3D.relative_to(ROOT))
    result["target"] = str(TARGET_B3D.relative_to(ROOT))
    result["target_sha256"] = __import__("hashlib").sha256(
        TARGET_B3D.read_bytes()
    ).hexdigest()
    result["spec"] = TANDEM_560H_NL500
    REPORT_PATH.write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
