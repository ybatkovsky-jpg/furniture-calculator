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
  var oldWidth = 0, oldDepth = 0, oldHeight = 0;
  var rightX = -1;
  for (var i = 0; i < panels.length; i++) {{
    var p = panels[i]; var name = String(p.Name);
    if (/Фасад|Двер|Ящик/i.test(name)) {{
      throw new Error("адаптация закрытого/ящичного корпуса не поддерживается");
    }}
    oldWidth = Math.max(oldWidth, p.GabMax.x);
    oldDepth = Math.max(oldDepth, p.GabMax.z);
    oldHeight = Math.max(oldHeight, p.GabMax.y);
    if (name.indexOf("Бок пр") >= 0) rightX = p.GabMax.x;
  }}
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
    if (dx !== 0 && name.indexOf("Бок пр") >= 0) {{
      p.TranslateGCS(NewVector(dx, 0, 0)); changed++; continue;
    }}
    var oldCmin = {{x: p.Contour.Min.x, y: p.Contour.Min.y}};
    var cw = p.ContourWidth, ch = p.ContourHeight;
    var newCw = cw, newCh = ch;
    var touched = false;
    if (dx !== 0 && gx >= 100) {{
      if (Math.abs(cw - gx) < Math.abs(ch - gx)) newCw += dx;
      else newCh += dx;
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
      moveX = oldMin.x - p.GabMin.x;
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
