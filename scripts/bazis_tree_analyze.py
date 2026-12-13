"""Разбор дерева объектов БАЗИС в технологическую сводку."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

EDGE_CODE = re.compile(r"K(\d+)x(\d+)", re.IGNORECASE)


def edge_geometry(material: str | None) -> tuple[float | None, float | None]:
    """K04x19 -> 0.4 x 19 мм; K04x43 -> 0.4 x 43 мм."""
    match = EDGE_CODE.search(material or "")
    if not match:
        return None, None
    raw_t, raw_w = match.groups()
    thickness = int(raw_t) / 10 if len(raw_t) <= 2 else float(raw_t)
    return thickness, float(raw_w)

HARDWARE_WORDS = (
    "евровинт",
    "саморез",
    "петля",
    "ручк",
    "опора",
    "газлифт",
    "направляющ",
    "tandembox",
    "legrabox",
    "movento",
)
HINGE_COMPONENT_WORDS = ("плечо", "чашка", "ответная", "поворот", "планка")
DRAWER_WORDS = ("ящик", "короб ящика")
MODULE_PREFIXES = ("ШН", "ШП", "МК-")
NON_SHEET_MATERIALS = ("хром", "чёрный", "черный", "металл")


def main() -> int:
    source = Path("temp/bazis_tree.json")
    if not source.exists():
        raise SystemExit("нет temp/bazis_tree.json — сначала выполните job tree")
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    objects = data.get("objects") or []
    panels = []
    edges = []
    hardware = Counter()
    hinge_components = Counter()
    drawer_components = Counter()
    modules = Counter()
    profiles = []
    for item in objects:
        name = str(item.get("name") or "")
        material = str(item.get("material") or "")
        w = float(item.get("w") or 0)
        h = float(item.get("h") or 0)
        t = float(item.get("thickness") or 0)
        non_sheet = any(word in material.casefold() for word in NON_SHEET_MATERIALS)
        if t > 0 and w > 0 and h > 0 and not non_sheet:
            panel = {
                "path": item.get("path"),
                "name": name,
                "w": w,
                "h": h,
                "t": t,
                "material": material,
                "butts": item.get("butts") or [],
                "contour": item.get("contour") or [],
            }
            panels.append(panel)
            for butt in panel["butts"]:
                contour = panel["contour"]
                elem = butt.get("elem")
                length = None
                if isinstance(elem, int) and 0 <= elem < len(contour):
                    length = contour[elem].get("len")
                edge_t, edge_w = edge_geometry(butt.get("material"))
                edges.append(
                    {
                        "panel": name,
                        "material": butt.get("material"),
                        "thickness": edge_t if edge_t is not None else butt.get("thickness"),
                        "width": edge_w if edge_w is not None else butt.get("width"),
                        "sign": butt.get("sign"),
                        "length_mm": length,
                    }
                )
        elif non_sheet or t < 0 or "профиль" in name.casefold():
            profiles.append(
                {"path": item.get("path"), "name": name, "thickness": t,
                 "material": material}
            )
        low = name.casefold()
        if name.startswith(MODULE_PREFIXES):
            modules[name] += 1
        elif any(word in low for word in HINGE_COMPONENT_WORDS) and "петл" in low:
            hinge_components[name] += 1
        elif any(word in low for word in DRAWER_WORDS):
            drawer_components[name] += 1
        elif any(word in low for word in HARDWARE_WORDS):
            hardware[name] += 1
    payload = {
        "version": "2026-12-13",
        "objects": len(objects),
        "panels": panels,
        "panel_count": len(panels),
        "edges": edges,
        "edge_count": len(edges),
        "edge_materials": dict(
            Counter(str(edge.get("material")) for edge in edges).most_common()
        ),
        "profiles": profiles,
        "hardware": dict(hardware.most_common()),
        "hinge_components": dict(hinge_components.most_common()),
        "drawer_components": dict(drawer_components.most_common()),
        "modules": dict(modules.most_common()),
        "notes": [
            "Длина кромки берётся из ObjLength элемента контура, если ElemIndex валиден.",
            "Фурнитура отделена от компонентов петель и деталей ящиков; количество требует подтверждения.",
        ],
    }
    Path("docs/bazis/tree_spec.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Дерево объектов БАЗИС — сводка",
        "",
        (
            f"Объектов: **{len(objects)}**, панелей: **{len(panels)}**, "
            f"кромочных записей: **{len(edges)}**, профилей: **{len(profiles)}**."
        ),
        "",
        f"Кромка по материалам: {payload['edge_materials']}",
        "",
        "Фурнитура по именам:",
    ]
    for name, count in payload["hardware"].items():
        lines.append(f"- {name} — {count}")
    Path("docs/bazis/TREE_SPEC.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"objects": len(objects), "panels": len(panels),
                      "edges": len(edges), "profiles": len(profiles)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
