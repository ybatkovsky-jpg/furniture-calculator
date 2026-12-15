"""Преобразовать 4-ящичную базу L3 в 2-ящичную и проверить геометрию.

Это параметрическая операция над имеющимся B3D, а не ручное создание
нового макета под каждый размер. Удаляются средние ящики, крайние фасады
растягиваются на освободившуюся высоту; ручки и крепёж удалённых ящиков
переносятся/удаляются. Результат подлежит проверке технолога.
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


def build_script(source: str, output: str) -> str:
    return r"""
function walkPanels(o, out) {
  var t = null; try { t = o.Thickness; } catch (e) {}
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (t !== null && t !== undefined) { out.push(o); return; }
  for (var i = 0; i < n; i++) { try { walkPanels(o.Objects[i], out); } catch (e) {} }
}
function walkAll(o, out) {
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (n === 0) { try { out.push(o); } catch (e) {}; return; }
  for (var i = 0; i < n; i++) { try { walkAll(o.Objects[i], out); } catch (e) {} }
}
function globalMid(o) {
  try { return (o.GabMin.y + o.GabMax.y) / 2; } catch (e) { return null; }
}
try {
  LoadModel(INPUTS["source"]);
  var panels = []; walkPanels(Model, panels);
  var remove = [], fronts = [], frontsBefore = 0;
  for (var i = 0; i < panels.length; i++) {
    var p = panels[i], n = String(p.Name), mid = (p.GabMin.y + p.GabMax.y) / 2;
    if (/Фасад ящика/i.test(n)) {
      frontsBefore++;
      if (mid > 280 && mid < 640) remove.push(p); else fronts.push(p);
    } else if (/Короб ящика/i.test(n)) {
      if (mid > 280 && mid < 640) remove.push(p);
    }
  }
  if (frontsBefore !== 4 || fronts.length !== 2) {
    throw new Error("ожидались 4 исходных ящика и 2 крайних фасада");
  }
  var all = []; walkAll(Model, all);
  var deleted = 0, movedHandles = 0;
  for (var i = 0; i < all.length; i++) {
    var o = all[i]; var n = String(o.Name || ""); var mid = globalMid(o);
    if (mid === null) continue;
    if (/Ручка/i.test(n)) {
      if (mid > 280 && mid < 640) { try { DeleteObject(o); deleted++; } catch (e) {} }
      else if (mid > 640) { try { o.TranslateGCS(NewVector(0, -90, 0)); movedHandles++; } catch (e) {} }
      else if (mid < 280) { try { o.TranslateGCS(NewVector(0, 90, 0)); movedHandles++; } catch (e) {} }
    } else if (mid > 280 && mid < 640) {
      var isF = false; try { isF = !!o.IsFastener; } catch (e) {}
      if (isF) { try { DeleteObject(o); deleted++; } catch (e) {} }
    }
  }
  for (var i = 0; i < remove.length; i++) { try { DeleteObject(remove[i]); } catch (e) {} }
  var resized = [];
  for (var i = 0; i < fronts.length; i++) {
    var p = fronts[i];
    var oldMin = {x: p.GabMin.x, y: p.GabMin.y, z: p.GabMin.z};
    var oldMax = {x: p.GabMax.x, y: p.GabMax.y, z: p.GabMax.z};
    var cw = p.ContourWidth, ch = p.ContourHeight;
    var cmin = {x: p.Contour.Min.x, y: p.Contour.Min.y};
    var newCh = ch + 180;
    p.Contour.Fit(cmin.x, cmin.y, cmin.x + cw, cmin.y + newCh);
    p.Build();
    var desiredMinY = oldMin.y > 640 ? oldMin.y - 180 : oldMin.y;
    p.TranslateGCS(NewVector(0, desiredMinY - p.GabMin.y, 0));
    p.Build();
    resized.push({
      oldMinY: oldMin.y, oldMaxY: oldMax.y,
      newMinY: p.GabMin.y, newMaxY: p.GabMax.y
    });
  }
  SaveModel(OUTPUT_PATH);
  var after = []; walkPanels(Model, after);
  var remainingFronts = 0, remainingBoxes = 0;
  for (var i = 0; i < after.length; i++) {
    if (/Фасад ящика/i.test(String(after[i].Name))) remainingFronts++;
    if (/Короб ящика/i.test(String(after[i].Name))) remainingBoxes++;
  }
  result.status = "success";
  result.frontsBefore = frontsBefore;
  result.remainingFronts = remainingFronts;
  result.remainingBoxes = remainingBoxes;
  result.removedPanels = remove.length;
  result.remainingPanels = after.length;
  result.deletedObjects = deleted;
  result.movedHandles = movedHandles;
  result.resized = resized;
} catch (e) {
  result.status = "error";
  result.error = String(e);
}
""".replace("OUTPUT_PATH", json.dumps(output))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report")
    args = parser.parse_args()
    source = Path(args.source).resolve()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    script = build_script(str(source), str(output))
    script = script.encode("ascii", "backslashreplace").decode("ascii")
    try:
        result = run_script(
            script, inputs={"source": str(source)},
            timeout=300, label="adapt_two_drawer_unit",
        )
    except Exception as exc:  # noqa: BLE001
        result = {"status": "error", "error": str(exc)}
    report = {
        "source": str(source), "output": str(output),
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
