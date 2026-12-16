"""Собрать панельный B3D-банк из исходной деталировки PRO100.

Это не выдуманная мебельная сборка: все исходные панели сохраняются
с размерами/толщиной/количеством и раскладываются на листе-банке для
проверки материала, площади и раскроя. Позиции в банке не являются
проектными координатами модулей.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.source_construction import (
    load_source_panels,
    load_source_profiles,
    source_panel_tree,
)
from scripts.bazis_script_runner import run_script

OUTBOX = Path("C:/Users/Public/BazisAcceptanceGateway/outbox")
GAP = 40.0
MAX_ROW_WIDTH = 6000.0


def layout_panels(panels: list[dict]) -> list[dict]:
    x = 0.0
    y = 0.0
    row_height = 0.0
    placed = []
    for panel in panels:
        width = float(panel["w"])
        height = float(panel["h"])
        if x > 0 and x + width > MAX_ROW_WIDTH:
            x = 0.0
            y += row_height + GAP
            row_height = 0.0
        placed.append({
            **panel,
            "x": x,
            "y": y,
        })
        x += width + GAP
        row_height = max(row_height, height)
    return placed


def build_script(panels: list[dict], output_path: str) -> str:
    specs = [
        {
            "name": panel["name"],
            "material": panel["material"],
            "w": float(panel["w"]),
            "h": float(panel["h"]),
            "t": float(panel["t"]),
            "x": float(panel["x"]),
            "y": float(panel["y"]),
        }
        for panel in panels
    ]
    specs_json = json.dumps(specs, ensure_ascii=True)
    output_json = json.dumps(output_path.replace("\\", "/"), ensure_ascii=True)
    return (
        "function walkPanels(o,out){"
        "var t=null;try{t=o.Thickness;}catch(e){}"
        "var n=0;try{n=o.Count||0;}catch(e){}"
        "if(t!==null&&t!==undefined){out.push(o);return;}"
        "for(var i=0;i<n;i++){try{walkPanels(o.Objects[i],out);}catch(e){}}}"
        "try{\n"
        "NewModel();\n"
        f"var specs={specs_json};\n"
        "var fallback='\\u041b\\u0414\\u0421\\u041f 16\\u043c\\u043c\\rLDSP/16';\n"
        "for(var i=0;i<specs.length;i++){\n"
        "  var s=specs[i];\n"
        "  var p=AddFrontPanel(s.x,s.y,s.x+s.w,s.y+s.h,0);\n"
        "  p.Name=s.name;\n"
        "  try{p.MaterialName=s.material;}catch(e){p.MaterialName=fallback;}\n"
        "  p.Thickness=s.t; p.Build(); Model.Add(p);\n"
        "}\n"
        f"SaveModel({output_json});\n"
        f"LoadModel({output_json});\n"
        "var all=[]; walkPanels(Model,all); var area=0;\n"
        "for(var j=0;j<all.length;j++){"
        "  var w=0,h=0;"
        "  try{w=all[j].ContourWidth||0;h=all[j].ContourHeight||0;}catch(e){}"
        "  area+=w*h;"
        "}\n"
        "result.panel_count=all.length;\n"
        "result.area_m2=area/1000000;\n"
        "result.status='success';\n"
        "} catch(e){ result.status='error'; result.error=String(e); }\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--details", required=True)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    rows = load_source_panels(args.details)
    tree = source_panel_tree(rows, project_name=args.project_id)
    for profile in load_source_profiles(args.details):
        dimensions = sorted(
            [
                float(profile["width_mm"]),
                float(profile["height_mm"]),
                float(profile["thickness_mm"]),
            ]
        )
        length = float(profile["length_mm"])
        section_height = dimensions[-1] if length != dimensions[-1] else dimensions[-2]
        section_thickness = dimensions[0]
        for index in range(int(profile["quantity"])):
            tree["panels"].append({
                "index": len(tree["panels"]),
                "name": profile["name"] or f"profile-{profile['line']}-{index}",
                "material": profile["material"],
                "w": length,
                "h": section_height,
                "t": section_thickness,
                "source_line": profile["line"],
                "source_material": profile["material"],
                "source_quantity_index": index,
            })
    panels = layout_panels(tree["panels"])
    if not panels:
        print("нет панелей")
        return 1
    OUTBOX.mkdir(parents=True, exist_ok=True)
    temporary = OUTBOX / f"{args.project_id}_SOURCE_PANELS.b3d"
    result = run_script(
        build_script(panels, str(temporary)),
        label=f"source_b3d_{args.project_id}",
        timeout=180,
    )
    if result.get("status") != "success":
        print(result)
        return 1
    expected_count = len(panels)
    expected_area = sum(
        float(panel["w"]) * float(panel["h"])
        for panel in panels
    ) / 1_000_000
    if int(result.get("panel_count") or 0) != expected_count:
        print(
            "B3D содержит", result.get("panel_count"),
            "элементов вместо", expected_count,
        )
        return 1
    if abs(float(result.get("area_m2") or 0) - expected_area) > 0.001:
        print(
            "Площадь B3D", result.get("area_m2"),
            "не совпала с исходной", round(expected_area, 4),
        )
        return 1
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(temporary.read_bytes())
    print(
        args.project_id,
        "panels", result.get("panel_count"),
        "b3d", destination,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
