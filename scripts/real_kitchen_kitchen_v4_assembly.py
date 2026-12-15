"""Собрать полную кухню версии 4 из восьми модулей.

Единый B3D: восемь модулей ``*_v6.b3d`` расставляются по фактической
компоновке ``bazis_real_kitchen.MODULES`` (T1, U1, U2, U3, L1, L2, L3, L4).
Также готовится геометрия и JSON с реальными артикулами трёх комплектаций
для Blender.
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

from app.services.bazis_real_kitchen import MODULES
from scripts.bazis_script_runner import run_script

LIBRARY = ROOT / "docs" / "bazis" / "working_library"
OUT_DIR = LIBRARY / "kitchen_v4"
OUT_DIR.mkdir(parents=True, exist_ok=True)
RAW = LIBRARY / "raw" / "final_all_modules.json"
OUTPUT_NAME = "REAL_KITCHEN_02_v4.b3d"
OUTPUT_PATH = Path("C:/Users/Public/BazisAcceptanceGateway/output") / OUTPUT_NAME
TARGET_B3D = OUT_DIR / OUTPUT_NAME
MANIFEST_PATH = OUT_DIR / "KITCHEN_V4_ASSEMBLY_2026-12-15.json"
GEOMETRY_PATH = OUT_DIR / "KITCHEN_V4_BLENDER_GEOMETRY_2026-12-15.json"

MODULE_IDS = ("L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1")
TIERS = ("base", "standard", "comfort")


def _unique_article(lines: list[dict], predicate) -> dict | None:
    found = [
        (line.get("article"), line.get("price_name"))
        for line in lines
        if predicate(line)
    ]
    unique = list(dict.fromkeys(found))
    if not unique:
        return None
    article, name = unique[0]
    return {"article": article, "price_name": name}


def tier_article_map(tier: str) -> dict:
    order = json.loads(
        (LIBRARY / f"ORDER_{tier.upper()}_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )
    lines = order["procurement"]["lines"]
    result = {
        "tier": tier,
        "name": order["name"],
        "financial": order["financial"],
        "articles": {
            "ldsp": _unique_article(
                lines, lambda line: line.get("role") == "ldsp"
            ),
            "hdf": _unique_article(
                lines, lambda line: line.get("role") == "hdf"
            ),
            "glass": _unique_article(
                lines, lambda line: line.get("role") == "glass"
            ),
            "edge": _unique_article(
                lines, lambda line: line.get("role") == "edge"
            ),
            "facades_18": _unique_article(
                lines,
                lambda line: line.get("role") == "facades"
                and "18" in str(line.get("price_name") or ""),
            ),
            "facades_16": _unique_article(
                lines,
                lambda line: line.get("role") == "facades"
                and "16" in str(line.get("price_name") or ""),
            ),
            "hinges": _unique_article(
                lines, lambda line: line.get("price_category") == "Петли"
            ),
            "handles": _unique_article(
                lines, lambda line: line.get("price_category") == "Ручки"
            ),
            "drawers": _unique_article(
                lines,
                lambda line: line.get("price_item_id") == 429,
            ),
        },
        "all_articles": sorted({
            line.get("article") for line in lines if line.get("article")
        }),
    }
    return result


def panel_role(material: str, thickness: float | None) -> str:
    text = str(material or "").casefold()
    if "ldsp" in text or "лдсп" in text:
        return "ldsp"
    if "f/" in text or "фасад" in text:
        return "facades_18" if (thickness or 0) >= 18 else "facades_16"
    if "ldvp" in text or "лдвп" in text or "хдф" in text or "hdf" in text:
        return "hdf"
    if "gls/" in text or "стекл" in text:
        return "glass"
    if "kb93" in text or "ppg108g" in text or "профил" in text:
        return "profile"
    return "other"


def build_geometry(tier_maps: dict[str, dict]) -> dict:
    raw = json.loads(RAW.read_text(encoding="utf-8"))["items"]
    positions = {
        item.key: {
            "x_mm": item.x_mm, "y_mm": item.y_mm,
            "width_mm": item.width_mm, "height_mm": item.height_mm,
            "depth_mm": item.depth_mm, "name": item.name,
        }
        for item in MODULES
    }
    modules = []
    for module_id in MODULE_IDS:
        tree = raw[module_id]
        pos = positions[module_id]
        panels = []
        for panel in tree["panels"]:
            bounds = panel["bounds"]
            thickness = float(panel.get("t") or 0)
            role = panel_role(panel.get("material"), thickness)
            panels.append({
                "name": panel.get("name"),
                "raw_material": panel.get("material"),
                "thickness_mm": thickness,
                "role": role,
                "bounds_mm": {
                    "min": [
                        bounds["min"][0] + pos["x_mm"],
                        bounds["min"][1] + pos["y_mm"],
                        bounds["min"][2],
                    ],
                    "max": [
                        bounds["max"][0] + pos["x_mm"],
                        bounds["max"][1] + pos["y_mm"],
                        bounds["max"][2],
                    ],
                },
            })
        modules.append({
            "id": module_id,
            "position": pos,
            "panel_count": len(panels),
            "panels": panels,
        })
    return {
        "project": "REAL-KITCHEN-02",
        "version": 4,
        "units": "mm",
        "modules": modules,
        "tiers": tier_maps,
        "note": (
            "Геометрия — фактические панели B3D v6; материалы — реальные "
            "артикулы действующего прайса каждой комплектации."
        ),
    }


def main() -> int:
    inputs = {
        mid: str((LIBRARY / "b3d" / f"{mid}_v6.b3d").resolve())
        for mid in MODULE_IDS
    }
    specs = []
    for module in MODULES:
        specs.append({
            "id": module.key,
            "x": module.x_mm,
            "y": module.y_mm,
            "z": 0,
        })
    script = r"""
try {
  NewModel();
  var specs = SPECS;
  result.specs = specs;
  for (var i = 0; i < specs.length; i++) {
    var spec = specs[i];
    var b = AddBlock("KIT_" + spec.id);
    b.Load(INPUTS[spec.id]);
    b.Build();
    b.Name = "KIT_" + spec.id;
    b.TranslateGCS(NewVector(spec.x, spec.y, spec.z));
    Model.Add(b);
  }
  SaveModel(OUTPATH);
  LoadModel(OUTPATH);
  result.reloadedBlocks = Model.Count;
  result.modules = [];
  for (var i = 0; i < Model.Count; i++) {
    var o = Model.Objects[i];
    var panels = 0;
    (function walk(x) {
      var t = null; try { t = x.Thickness; } catch (e) {}
      var n = 0; try { n = x.Count || 0; } catch (e) {}
      if (t !== null && t !== undefined) { panels++; return; }
      for (var j = 0; j < n; j++) { try { walk(x.Objects[j]); } catch (e) {} }
    })(o);
    result.modules.push({
      name: String(o.Name), panels: panels,
      bounds: {min:[o.GabMin.x,o.GabMin.y,o.GabMin.z],
               max:[o.GabMax.x,o.GabMax.y,o.GabMax.z]}
    });
  }
  var all = [];
  Model.forEachPanel(function(p) { all.push(p); });
  result.totalPanels = all.length;
  result.status = "success";
} catch (e) {
  result.status = "error";
  result.error = String(e);
}
"""
    script = script.replace("SPECS", json.dumps(specs, ensure_ascii=True))
    script = script.replace(
        "OUTPATH", json.dumps(str(OUTPUT_PATH).replace("\\", "/"))
    )
    result = run_script(
        script, inputs=inputs, timeout=600, label="kitchen_v4_assembly"
    )
    if result.get("status") != "success":
        raise RuntimeError(result.get("error") or "assembly failed")
    if not OUTPUT_PATH.is_file():
        raise RuntimeError(f"missing assembly output: {OUTPUT_PATH}")
    shutil.copy2(OUTPUT_PATH, TARGET_B3D)
    tiers = {tier: tier_article_map(tier) for tier in TIERS}
    geometry = build_geometry(tiers)
    GEOMETRY_PATH.write_text(
        json.dumps(geometry, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    manifest = {
        "project": "REAL-KITCHEN-02",
        "version": 4,
        "generated_by": "BASIS 2022.12 через scripts/bazis_script_runner.py",
        "b3d": {
            "file": f"kitchen_v4/{OUTPUT_NAME}",
            "sha256": hashlib.sha256(TARGET_B3D.read_bytes()).hexdigest(),
            "bytes": TARGET_B3D.stat().st_size,
        },
        "positions": {
            item.key: {
                "x_mm": item.x_mm, "y_mm": item.y_mm,
                "width_mm": item.width_mm, "height_mm": item.height_mm,
                "depth_mm": item.depth_mm,
            }
            for item in MODULES
        },
        "modules": result.get("modules"),
        "total_panels": sum(
            int(item.get("panels") or 0)
            for item in result.get("modules") or []
        ),
        "panels_from_model_foreach": result.get("totalPanels"),
        "tiers": tiers,
        "source_modules": {
            mid: hashlib.sha256(
                (LIBRARY / "b3d" / f"{mid}_v6.b3d").read_bytes()
            ).hexdigest()
            for mid in MODULE_IDS
        },
        "note": (
            "Единый B3D и Blender-сцена используют фактическое расположение "
            "восьми модулей. Артикулы — действующий прайс, не БАЗИС-демо."
        ),
    }
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({
        "b3d": manifest["b3d"],
        "total_panels": manifest["total_panels"],
        "modules": [
            {"name": item.get("name"), "panels": item.get("panels"),
             "bounds": item.get("bounds")}
            for item in result.get("modules") or []
        ],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
