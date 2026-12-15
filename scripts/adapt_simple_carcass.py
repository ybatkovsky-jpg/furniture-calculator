"""Адаптация простого открытого корпуса B3D по ширине/глубине.

Ограничение текущей версии: корпус без фасадов и готовых ящиков.
Панели меняются через Contour.Fit с сохранением привязки; правые/передние
элементы и крепёж переносятся. Результат проверяется на целостность
панелей, габаритов и попадание отверстий внутрь панелей.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.bazis_script_runner import run_script


def build_script(
    source: str,
    output: str,
    width: float | None,
    depth: float | None,
) -> str:
    return f"""
function walkPanels(o, out) {{
  var t = null; try {{ t = o.Thickness; }} catch (e) {{}}
  var n = 0; try {{ n = o.Count || 0; }} catch (e) {{}}
  if (t !== null && t !== undefined) {{ out.push(o); return; }}
  for (var i = 0; i < n; i++) {{
    try {{ walkPanels(o.Objects[i], out); }} catch (e) {{}}
  }}
}}
function walkAll(o, out) {{
  var n = 0; try {{ n = o.Count || 0; }} catch (e) {{}}
  if (n === 0) {{ try {{ out.push(o); }} catch (e) {{}}; return; }}
  for (var i = 0; i < n; i++) {{
    try {{ walkAll(o.Objects[i], out); }} catch (e) {{}}
  }}
}}
function globalPos(f) {{
  try {{ return f.ToGlobal(f.Position); }} catch (e) {{}}
  try {{ return f.Position; }} catch (e) {{}}
  return null;
}}
try {{
  LoadModel(INPUTS["source"]);
  var panels = []; walkPanels(Model, panels);
  var minX = 1e9, minY = 1e9, minZ = 1e9;
  var maxX = -1e9, maxY = -1e9, maxZ = -1e9;
  var rightX = -1;
  var doorPanels = 0, drawerPanels = 0, drawerFronts = 0;
  for (var i = 0; i < panels.length; i++) {{
    var p = panels[i]; var name = String(p.Name);
    if (/Ящик/i.test(name)) {{
      drawerPanels++;
      if (/Фасад ящика/i.test(name)) drawerFronts++;
    }}
    else if (/Фасад|Двер/i.test(name)) doorPanels++;
    minX = Math.min(minX, p.GabMin.x); maxX = Math.max(maxX, p.GabMax.x);
    minY = Math.min(minY, p.GabMin.y); maxY = Math.max(maxY, p.GabMax.y);
    minZ = Math.min(minZ, p.GabMin.z); maxZ = Math.max(maxZ, p.GabMax.z);
    if (name.indexOf("Бок пр") >= 0) rightX = p.GabMax.x;
  }}
  var oldWidth = maxX - minX;
  var oldHeight = maxY - minY;
  var oldDepth = maxZ - minZ;
  if (drawerPanels > 0 && drawerFronts !== 2) {{
    throw new Error("поддерживаются только двухъящичные корпуса");
  }}
  if (doorPanels > 0 && drawerPanels > 0) {{
    throw new Error("смешанный корпус с дверями и ящиками не поддерживается");
  }}
  if (doorPanels > 0 && doorPanels !== 2) {{
    throw new Error("поддерживаются только двухдверные корпуса");
  }}
  result.doorPanels = doorPanels;
  var dx = {f"{float(width)} - oldWidth" if width is not None else "0"};
  var dz = {f"{float(depth)} - oldDepth" if depth is not None else "0"};
  if (dx !== 0 && rightX < 0) throw new Error("не найдена правая боковина");
  result.before = {{width: oldWidth, depth: oldDepth, height: oldHeight,
                    panels: panels.length}};
  result.actions = {{dx: dx, dz: dz}};
  var all = []; walkAll(Model, all);
  var fastenerCount = 0, movedFasteners = 0;
  for (var i = 0; i < all.length; i++) {{
    var f = all[i]; var isFastener = false;
    try {{ isFastener = !!f.IsFastener; }} catch (e) {{}}
    if (!isFastener) continue;
    fastenerCount++;
    var gp = globalPos(f);
    if (!gp) continue;
    var move = false;
    var fname = String(f.Name || "");
    var isHandle = /Ручка/i.test(fname);
    if (dx !== 0 && isHandle) {{
      var hx = drawerFronts > 0 ? dx / 2 : (gp.x < oldWidth / 2 ? dx / 4 : dx * 3 / 4);
      try {{
        f.TranslateGCS(NewVector(hx, 0, dz));
        movedFasteners++;
      }} catch (e) {{}}
      continue;
    }}
    if (isHandle && dz === 0) continue;
    if (dx !== 0 && gp.x > rightX - 70) move = true;
    if (dz !== 0 && gp.z > oldDepth * 0.8) move = true;
    if (move) {{
      try {{
        f.TranslateGCS(NewVector(dx, 0, dz));
        movedFasteners++;
      }} catch (e) {{}}
    }}
  }}
  result.fasteners = {{total: fastenerCount, moved: movedFasteners}};
  var changed = 0;
  for (var i = 0; i < panels.length; i++) {{
    var p = panels[i]; var name = String(p.Name);
    var oldMin = {{x: p.GabMin.x, y: p.GabMin.y, z: p.GabMin.z}};
    var oldMax = {{x: p.GabMax.x, y: p.GabMax.y, z: p.GabMax.z}};
    var gx = oldMax.x - oldMin.x, gy = oldMax.y - oldMin.y,
        gz = oldMax.z - oldMin.z;
    var isDoor = !/Ящик/i.test(name) && /Фасад|Двер/i.test(name);
    var isRightDoor = isDoor && name.indexOf("пр") >= 0;
    if (dx !== 0 && name.indexOf("Бок пр") >= 0) {{
      p.TranslateGCS(NewVector(dx, 0, 0)); changed++; continue;
    }}
    if (dx !== 0 && /Короб ящика/i.test(name) && /боковина/i.test(name)
        && oldMin.x > oldWidth / 2) {{
      p.TranslateGCS(NewVector(dx, 0, 0)); changed++; continue;
    }}
    var oldCmin = {{x: p.Contour.Min.x, y: p.Contour.Min.y}};
    var cw = p.ContourWidth, ch = p.ContourHeight;
    var newCw = cw, newCh = ch;
    var touched = false;
    if (dx !== 0 && (gx >= 100 || isDoor)) {{
      var widthDelta = isDoor ? dx / 2 : dx;
      if (Math.abs(cw - gx) < Math.abs(ch - gx)) newCw += widthDelta;
      else newCh += widthDelta;
      touched = true;
    }}
    if (dz !== 0 && gz >= 100) {{
      if (Math.abs(cw - gz) < Math.abs(ch - gz)) newCw += dz;
      else newCh += dz;
      touched = true;
    }}
    if (touched) {{
      p.Contour.Fit(oldCmin.x, oldCmin.y,
                    oldCmin.x + newCw, oldCmin.y + newCh);
      p.Build();
    }}
    var moveX = 0, moveZ = 0;
    if (dx !== 0 && touched) {{
      var desiredMinX = oldMin.x + (isRightDoor ? dx / 2 : 0);
      moveX = desiredMinX - p.GabMin.x;
    }}
    if (dz !== 0) {{
      if (gz >= 100 && touched) {{
        moveZ = oldMin.z - p.GabMin.z;
      }} else if (oldMin.z > oldDepth * 0.5) {{
        moveZ = dz;
      }}
    }}
    if (moveX !== 0 || moveZ !== 0) {{
      p.TranslateGCS(NewVector(moveX, 0, moveZ));
      p.Build();
    }}
    if (touched || moveX !== 0 || moveZ !== 0) changed++;
  }}
  SaveModel(OUTPATH);
  var after = []; walkPanels(Model, after);
  var bounds = {{min: [1e9, 1e9, 1e9], max: [-1e9, -1e9, -1e9]}};
  var badHoles = 0;
  var badHoleDetails = [];
  for (var i = 0; i < after.length; i++) {{
    var q = after[i];
    for (var a = 0; a < 3; a++) {{
      var mn = a === 0 ? q.GabMin.x : a === 1 ? q.GabMin.y : q.GabMin.z;
      var mx = a === 0 ? q.GabMax.x : a === 1 ? q.GabMax.y : q.GabMax.z;
      if (mn < bounds.min[a]) bounds.min[a] = mn;
      if (mx > bounds.max[a]) bounds.max[a] = mx;
    }}
    try {{
      var fs = q.FindConnectedFasteners();
      for (var fi = 0; fi < fs.length; fi++) {{
        var f = fs[fi]; var holes = f.Holes;
        for (var hi = 0; hi < holes.Count; hi++) {{
          var gp = f.ToGlobal(holes[hi].Position);
          if (gp.x < q.GabMin.x - 1 || gp.x > q.GabMax.x + 1 ||
              gp.y < q.GabMin.y - 1 || gp.y > q.GabMax.y + 1 ||
              gp.z < q.GabMin.z - 1 || gp.z > q.GabMax.z + 1) {{
            badHoles++;
            if (badHoleDetails.length < 20) {{
              badHoleDetails.push({{
                panel: String(q.Name),
                fastener: String(f.Name),
                hole: [gp.x, gp.y, gp.z],
                panel_min: [q.GabMin.x, q.GabMin.y, q.GabMin.z],
                panel_max: [q.GabMax.x, q.GabMax.y, q.GabMax.z]
              }});
            }}
          }}
        }}
      }}
    }} catch (e) {{}}
  }}
  result.after = {{
    width: bounds.max[0] - bounds.min[0],
    depth: bounds.max[2] - bounds.min[2],
    height: bounds.max[1] - bounds.min[1],
    panels: after.length,
    changedPanels: changed,
    badHoles: badHoles,
    badHoleDetails: badHoleDetails,
    needs_tech_review: badHoles > 0,
    production_ready: badHoles === 0,
    bounds: bounds
  }};
  result.status = "success";
}} catch (e) {{
  result.status = "error";
  result.error = String(e);
}}
""".replace("OUTPATH", json.dumps(output))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--width", type=float)
    parser.add_argument("--depth", type=float)
    parser.add_argument("--report")
    args = parser.parse_args()
    source = Path(args.source).resolve()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    script = build_script(str(source), str(output), args.width, args.depth)
    script = script.encode("ascii", "backslashreplace").decode("ascii")
    try:
        result = run_script(
            script, inputs={"source": str(source)},
            timeout=300, label="adapt_simple_carcass",
        )
    except Exception as exc:  # noqa: BLE001 — фиксируем отказ в отчёте
        result = {"status": "error", "error": str(exc)}
    report = {
        "source": str(source),
        "output": str(output),
        "requested": {"width": args.width, "depth": args.depth},
        "result": result,
    }
    if args.report:
        Path(args.report).write_text(
            json.dumps(report, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if result.get("status") == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
