"""Испытание B: параметрическая тумба 600 -> 650 (собственная библиотека)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.domain.parametric_templates import template_bom


def dump(width):
    d = template_bom("lower_door", width_mm=width)
    m = d["module"]
    print(f"=== width={width} ===")
    print("module:", {k: m.get(k) for k in ("type", "width", "depth", "height", "shelves")})
    print("hardware:", d.get("hardware"))
    print("edge_m:", d.get("edge_m"), "area_m2:", d.get("area_m2"),
          "parts:", d.get("parts"), "total_pieces:", d.get("total_pieces"))
    for p in d.get("details") or []:
        print(f"  {p.get('name'):18s} {p.get('width_mm'):5} x {p.get('height_mm'):4} "
              f"t={p.get('thickness_mm')} q={p.get('quantity')} "
              f"mat={p.get('material')} grain={p.get('grain_direction')} "
              f"edges={[(e.get('side'), e.get('thickness_mm'), e.get('length_mm')) for e in (p.get('edges') or [])]}")
    print()
    return d


a = dump(600)
b = dump(650)

pa = {p["name"]: p for p in a["details"]}
pb = {p["name"]: p for p in b["details"]}
print("=== diff 600 -> 650 ===")
for name in sorted(set(pa) | set(pb)):
    x, y = pa.get(name), pb.get(name)
    if x and y and (x["width_mm"], x["height_mm"]) != (y["width_mm"], y["height_mm"]):
        print(f"  {name}: {x['width_mm']}x{x['height_mm']} -> {y['width_mm']}x{y['height_mm']}")
    elif x and y and [e.get("length_mm") for e in x.get("edges") or []] != \
            [e.get("length_mm") for e in y.get("edges") or []]:
        print(f"  {name}: edge lengths changed")
print("hardware same:", a.get("hardware") == b.get("hardware"))
print("edge_m:", a.get("edge_m"), "->", b.get("edge_m"))
print("area_m2:", a.get("area_m2"), "->", b.get("area_m2"))
print()
print("=== проверка геометрии 600 ===")
for p in a["details"]:
    if p["name"] in {"Дно", "Крыша"}:
        print(f"  {p['name']}: {p['width_mm']} мм при габарите модуля 600 мм -> "
              f"выступ {p['width_mm'] - 600} мм")
    if p["name"] == "Боковина":
        print(f"  Боковина: {p['width_mm']} (глубина) x {p['height_mm']} (высота) при "
              f"габарите 560x716")
