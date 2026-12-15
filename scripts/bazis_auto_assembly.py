"""Собрать подтверждённый заказ в БАЗИС и посчитать деталировку из B3D.

Вход — подтверждённый JSON модулей. Подбор идёт по универсальному
каталогу; для сборки допускаются только точные библиотечные конструкции.
Затем единый B3D собирается, из него извлекается фактическое дерево
панелей/фурнитуры и только по нему считается смета.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_auto_pipeline import (
    assembly_specs,
    detailing_from_b3d_trees,
    plan_order,
)
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    PROFILE_SOURCES,
    library_price_matches,
)
from app.services.pricing_policy import load_policy_from_sqlite
from scripts.bazis_script_runner import run_script

OUTPUT_DIR = Path("C:/Users/Public/BazisAcceptanceGateway/output")
ORDERS_DIR = LIBRARY_DIR / "orders"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


def _assembly_script(specs: list[dict], output_path: Path) -> str:
    body = r"""
try {
  NewModel();
  var specs = SPECS;
  for (var i = 0; i < specs.length; i++) {
    var spec = specs[i];
    var b = AddBlock("MOD_" + spec.id);
    b.Load(INPUTS[spec.id]);
    b.Build();
    b.Name = "MOD_" + spec.id;
    b.TranslateGCS(NewVector(spec.x, spec.y, spec.z));
    Model.Add(b);
  }
  SaveModel(OUTPATH);
  LoadModel(OUTPATH);
  result.blocks = [];
  for (var i = 0; i < Model.Count; i++) {
    var o = Model.Objects[i];
    result.blocks.push({name: String(o.Name), count: o.Count});
  }
  result.status = "success";
} catch (e) {
  result.status = "error";
  result.error = String(e);
}
"""
    return (
        body.replace("SPECS", json.dumps(specs, ensure_ascii=True))
        .replace(
            "OUTPATH",
            json.dumps(str(output_path).replace("\\", "/"), ensure_ascii=True),
        )
    )


def _tree_script() -> str:
    return r"""
function walkPanels(o, out) {
  var t = null; try { t = o.Thickness; } catch (e) {}
  var n = 0; try { n = o.Count || 0; } catch (e) {}
  if (t !== null && t !== undefined) { out.push(o); return; }
  for (var i = 0; i < n; i++) {
    try { walkPanels(o.Objects[i], out); } catch (e) {}
  }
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
  LoadModel(INPUTS["order"]);
  result.items = {};
  for (var k = 0; k < Model.Count; k++) {
    var block = Model.Objects[k];
    var blockName = String(block.Name);
    if (blockName.indexOf("MOD_") !== 0) continue;
    var key = blockName.substring(4);
    var ps = [];
    walkPanels(block, ps);
    var mod = {panels: [], leaves: []};
    for (var i = 0; i < ps.length; i++) {
      var p = ps[i];
      var rec = {
        index: i, name: String(p.Name), material: String(p.MaterialName),
        w: p.ContourWidth, h: p.ContourHeight, t: p.Thickness,
        bounds: {min: [p.GabMin.x, p.GabMin.y, p.GabMin.z],
                 max: [p.GabMax.x, p.GabMax.y, p.GabMax.z]},
        holes: [], cuts: [], butts: [], contour: [],
        connected_fasteners: 0, unassigned_holes: 0,
        use_in_cnc: null, has_params: null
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
      } catch (e) { rec.cuts_error = String(e); }
      try {
        var fs = p.FindConnectedFasteners();
        rec.connected_fasteners = fs.length;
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
          }
        }
      } catch (e) { rec.fasteners_error = String(e); }
      mod.panels.push(rec);
    }
    walkLeaves(block, mod.leaves);
    result.items[key] = mod;
  }
  result.status = "success";
} catch (e) {
  result.status = "error";
  result.error = String(e);
}
"""


def _panel_count(trees: dict) -> int:
    return sum(
        len(tree.get("panels") or []) for tree in trees.values()
    )


def process_order(order_path: Path, *, output_dir: Path | None = None) -> dict:
    started = time.perf_counter()
    order = json.loads(order_path.read_text(encoding="utf-8"))
    order_id = str(order.get("order_id") or "").strip()
    if not order_id:
        raise ValueError("в входном JSON нет order_id")
    if order.get("confirmed") is not True:
        raise ValueError("заказ не подтверждён менеджером")
    target_dir = (output_dir or ORDERS_DIR / _safe(order_id))
    target_dir.mkdir(parents=True, exist_ok=True)
    plan_started = time.perf_counter()
    plan = plan_order(order)
    plan_seconds = round(time.perf_counter() - plan_started, 3)
    (target_dir / f"{_safe(order_id)}_PLAN.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    if not plan["buildable"]:
        result = {
            "order_id": order_id,
            "status": "blocked",
            "detailing_source": None,
            "client_price_allowed": False,
            "blocking": plan["blocking"],
            "options": [
                {
                    "module_id": row["module_id"],
                    "message": row["message"],
                    "options": row["options"],
                }
                for row in plan["modules"]
            ],
            "source": str(order_path.relative_to(ROOT))
            if order_path.is_relative_to(ROOT) else str(order_path),
            "timings": {
                "recognition": 0.0,
                "confirmation": 0.0,
                "plan": plan_seconds,
                "total": round(time.perf_counter() - started, 3),
            },
        }
        (target_dir / f"{_safe(order_id)}_RESULT.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return result

    specs = assembly_specs(plan)
    output_name = f"{_safe(order_id)}.b3d"
    output_path = OUTPUT_DIR / output_name
    inputs = {
        spec["id"]: str((LIBRARY_DIR / spec["b3d_file"]).resolve())
        for spec in specs
    }
    assembly_started = time.perf_counter()
    assembly = run_script(
        _assembly_script(specs, output_path),
        inputs=inputs,
        timeout=600,
        label="auto_" + _safe(order_id),
    )
    if assembly.get("status") != "success" or not output_path.is_file():
        raise RuntimeError(assembly.get("error") or "сборка B3D не удалась")
    assembly_seconds = round(time.perf_counter() - assembly_started, 3)
    target_b3d = target_dir / output_name
    shutil.copy2(output_path, target_b3d)
    manifest = {
        "order_id": order_id,
        "project": order_id,
        "version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "generated_by": "BASIS 2022.12 через scripts/bazis_script_runner.py",
        "b3d": {
            "file": str(target_b3d.relative_to(LIBRARY_DIR)),
            "sha256": _sha256(target_b3d),
            "size_bytes": target_b3d.stat().st_size,
        },
        "specs": specs,
        "blocks": assembly.get("blocks") or [],
    }
    (target_dir / f"{_safe(order_id)}_ASSEMBLY.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    tree_started = time.perf_counter()
    tree_result = run_script(
        _tree_script(),
        inputs={"order": str(target_b3d.resolve())},
        timeout=600,
        label="auto_tree_" + _safe(order_id),
    )
    if tree_result.get("status") != "success":
        raise RuntimeError(tree_result.get("error") or "извлечение дерева не удалось")
    tree_seconds = round(time.perf_counter() - tree_started, 3)
    trees = tree_result.get("items") or {}
    (target_dir / f"{_safe(order_id)}_TREE.json").write_text(
        json.dumps(trees, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    total_panels = _panel_count(trees)
    profile_panel_count = sum(
        1
        for tree in trees.values()
        for panel in tree.get("panels") or []
        if str(panel.get("material") or "") in PROFILE_SOURCES
    )
    manifest["total_panels"] = total_panels
    manifest["tree_file"] = str(
        (target_dir / f"{_safe(order_id)}_TREE.json").relative_to(
            LIBRARY_DIR
        )
    )
    (target_dir / f"{_safe(order_id)}_ASSEMBLY.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    price_catalog = load_project_catalog()
    policy = load_policy_from_sqlite(ROOT / "data" / "furniture.db")
    estimate_started = time.perf_counter()
    estimate = detailing_from_b3d_trees(
        plan,
        trees,
        price_catalog=price_catalog,
        policy=policy,
        tier_key=plan.get("tier") or "base",
        matches=library_price_matches(plan.get("tier") or "base"),
    )
    estimate_seconds = round(time.perf_counter() - estimate_started, 3)
    estimate_panels = sum(
        len(product.get("panels") or [])
        for product in (estimate.get("specification") or {}).get("products") or []
    )
    result = {
        "order_id": order_id,
        "status": "assembled",
        "detailing_source": "assembled_b3d_tree",
        "client_price_allowed": bool(
            estimate.get("client_price", {}).get("available")
        ),
        "plan": plan,
        "specs": specs,
        "b3d_file": str(target_b3d.relative_to(LIBRARY_DIR)),
        "b3d_sha256": _sha256(target_b3d),
        "tree_file": str(
            (target_dir / f"{_safe(order_id)}_TREE.json").relative_to(
                LIBRARY_DIR
            )
        ),
        "assembly_file": str(
            (target_dir / f"{_safe(order_id)}_ASSEMBLY.json").relative_to(
                LIBRARY_DIR
            )
        ),
        "geometry": {
            "total_panels": total_panels,
            "profile_panel_count": profile_panel_count,
            "billable_panel_count": total_panels - profile_panel_count,
            "estimate_panel_count": estimate_panels,
            "consistency": (
                total_panels - profile_panel_count == estimate_panels
            ),
        },
        "estimate": estimate,
        "source": str(order_path.relative_to(ROOT))
        if order_path.is_relative_to(ROOT) else str(order_path),
        "timings": {
            "recognition": 0.0,
            "confirmation": 0.0,
            "plan": plan_seconds,
            "assembly": assembly_seconds,
            "tree_extraction": tree_seconds,
            "estimate": estimate_seconds,
            "total": round(time.perf_counter() - started, 3),
        },
    }
    (target_dir / f"{_safe(order_id)}_RESULT.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--out-dir")
    args = parser.parse_args()
    result = process_order(
        Path(args.input).resolve(),
        output_dir=Path(args.out_dir).resolve() if args.out_dir else None,
    )
    print(json.dumps({
        "order_id": result["order_id"],
        "status": result["status"],
        "client_price_allowed": result["client_price_allowed"],
        "blocking": result.get("blocking") or [],
        "b3d_file": result.get("b3d_file"),
        "detailing_source": result.get("detailing_source"),
        "geometry": result.get("geometry"),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
