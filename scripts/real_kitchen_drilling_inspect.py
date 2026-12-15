"""Штатное получение сверловки БАЗИС через TFastener.FindConnectedFasteners."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.bazis_script_runner import run_script

B3D_DIR = ROOT / "docs" / "bazis" / "working_library" / "b3d"
RAW = ROOT / "docs" / "bazis" / "working_library" / "raw" / "final_all_modules.json"
OUT = ROOT / "docs" / "bazis" / "working_library" / "raw" / "drilling_all_modules.json"

MODULE_IDS = ("L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1")


def main() -> int:
    inputs = {
        module_id: str((B3D_DIR / (
            f"{module_id}_v2.b3d" if module_id in {"L3", "U3"}
            else f"{module_id}_v1.b3d"
        )).resolve())
        for module_id in MODULE_IDS
    }
    body = r'''
function walkPanels(o, out) {
  var t = null; try { t = o.Thickness; } catch (e) {}
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (t !== null && t !== undefined) { out.push(o); return; }
  for (var i = 0; i < n; i++) { try { walkPanels(o.Objects[i], out); } catch (e) {} }
}
function walkLeaves(o, out) {
  var t = null; try { t = o.Thickness; } catch (e) {}
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (t === null || t === undefined) {
    if (n === 0) {
      try {
        out.push({
          name: String(o.Name),
          bounds: {min: [o.GabMin.x, o.GabMin.y, o.GabMin.z],
                   max: [o.GabMax.x, o.GabMax.y, o.GabMax.z]}
        });
      } catch (e) {}
      return;
    }
    for (var i = 0; i < n; i++) {
      try { walkLeaves(o.Objects[i], out); } catch (e) {}
    }
  }
}
function vec(v) { return v ? [v.x, v.y, v.z] : null; }
function inside(gp, p, tol) {
  return gp && gp.x >= p.GabMin.x - tol && gp.x <= p.GabMax.x + tol
      && gp.y >= p.GabMin.y - tol && gp.y <= p.GabMax.y + tol
      && gp.z >= p.GabMin.z - tol && gp.z <= p.GabMax.z + tol;
}
try {
  result.items = {};
  for (var key in INPUTS) {
    NewModel();
    var b = AddBlock(key);
    b.Load(INPUTS[key]);
    Model.Add(b);
    var ps = [];
    walkPanels(b, ps);
    var mod = {panels: [], leaves: [], fasteners_total: 0, holes_total: 0,
               holes_unassigned: 0, cuts_total: 0};
    for (var i = 0; i < ps.length; i++) {
      var p = ps[i];
      var rec = {
        index: i, name: String(p.Name), material: String(p.MaterialName),
        w: p.ContourWidth, h: p.ContourHeight, t: p.Thickness,
        bounds: {min: [p.GabMin.x, p.GabMin.y, p.GabMin.z],
                 max: [p.GabMax.x, p.GabMax.y, p.GabMax.z]},
        holes: [], cuts: [], butts: [], contour: [], connected_fasteners: 0,
        unassigned_holes: 0, use_in_cnc: null, has_params: null
      };
      try {
        for (var ki = 0; ki < p.Contour.Count; ki++) {
          rec.contour.push(p.Contour.Objects[ki].ObjLength());
        }
      } catch (e) { rec.contour_error = String(e); }
      try { rec.use_in_cnc = p.UseInCNC; } catch (e) {}
      try { rec.has_params = p.HasParams; } catch (e) {}
      try {
        for (var bi = 0; bi < p.Butts.Count; bi++) {
          var bt = p.Butts[bi];
          rec.butts.push({
            material: String(bt.Material), sign: String(bt.Sign),
            elem: bt.ElemIndex, width: bt.Width, thickness: bt.Thickness,
            overhang: bt.Overhung, allowance: bt.Allowance,
            clip_panel: bt.ClipPanel
          });
        }
      } catch (e) { rec.butts_error = String(e); }
      try {
        var cs = p.Cuts;
        for (var ci = 0; ci < cs.Count; ci++) {
          var c = cs.Cuts[ci];
          var tr = c.Trajectory;
          var con = c.Contour;
          rec.cuts.push({
            name: String(c.Name), sign: String(c.Sign),
            trajectory_count: tr.Count,
            trajectory_width: tr.Width, trajectory_height: tr.Height,
            trajectory_min: vec(tr.Min), trajectory_max: vec(tr.Max),
            contour_width: con.Width, contour_height: con.Height
          });
        }
        mod.cuts_total += rec.cuts.length;
      } catch (e) { rec.cuts_error = String(e); }
      try {
        var fs = p.FindConnectedFasteners();
        rec.connected_fasteners = fs.length;
        mod.fasteners_total += fs.length;
        for (var fi = 0; fi < fs.length; fi++) {
          var f = fs[fi];
          var holes = f.Holes;
          for (var hi = 0; hi < holes.Count; hi++) {
            var h = holes[hi];
            var gp = f.ToGlobal(h.Position);
            var dirG = null;
            try { dirG = f.NToGlobal(h.Direction); } catch (e) {}
            if (!inside(gp, p, 0.75)) {
              rec.unassigned_holes += 1;
              mod.holes_unassigned += 1;
              continue;
            }
            var lp = null; try { lp = p.ToObject(gp); } catch (e) {}
            var dirL = null; try { dirL = p.NToObject(dirG); } catch (e) {}
            rec.holes.push({
              fastener: String(f.Name), tag: String(h.Tag),
              diameter: h.Diameter, depth: h.Depth,
              radius: h.Radius, drill_mode: String(h.DrillMode),
              optional: h.Optional,
              position_global: vec(gp), position_local: vec(lp),
              direction_global: vec(dirG), direction_local: vec(dirL)
            });
            mod.holes_total += 1;
          }
        }
      } catch (e) { rec.fasteners_error = String(e); }
      mod.panels.push(rec);
    }
    walkLeaves(b, mod.leaves);
    result.items[key] = mod;
  }
  result.status = 'success';
} catch (e) { result.status = 'error'; result.error = String(e); }
'''
    result = run_script(body, inputs=inputs, timeout=420, label="drilling_inspect")
    if result.get("status") != "success":
        raise RuntimeError(result.get("error") or "Bazis drilling inspection failed")
    OUT.write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    # Полный RAW: геометрия, кромки, пазы, сверловка и листья фурнитуры.
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    checked = {}
    for module_id in MODULE_IDS:
        inspected = result["items"][module_id]
        original = raw["items"][module_id]["panels"]
        if len(inspected["panels"]) != len(original):
            raise RuntimeError(
                f"{module_id}: panel count differs "
                f"{len(inspected['panels'])} != {len(original)}"
            )
        for old, new in zip(original, inspected["panels"]):
            if old.get("name") != new.get("name"):
                raise RuntimeError(
                    f"{module_id}: panel order differs "
                    f"{old.get('name')} != {new.get('name')}"
                )
        raw["items"][module_id]["panels"] = inspected["panels"]
        raw["items"][module_id]["leaves"] = inspected.get("leaves", [])
        checked[module_id] = {
            "panels": len(original),
            "holes": inspected["holes_total"],
            "fasteners": inspected["fasteners_total"],
            "unassigned": inspected["holes_unassigned"],
            "cuts": inspected["cuts_total"],
        }
    raw["items"] = {
        module_id: {
            "panels": raw["items"][module_id]["panels"],
            "leaves": raw["items"][module_id]["leaves"],
        }
        for module_id in MODULE_IDS
    }
    RAW.write_text(
        json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(checked, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
