"""P2.1: библиотека модулей из 15 шаблонов и 10 подтверждённых эталонов."""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.domain.parametric_templates import TEMPLATES  # noqa: E402
from scripts.pro100_details_parse import parse_line  # noqa: E402

CONSTRUCTION_DEFAULT = {
    "top_mode": "between_sides",
    "body_thickness": 16,
    "shelf_offset": 20,
    "facade_gap": 2,
    "back_mode": "overlay",
    "edge_sides": ["front"],
}

UNIVERSAL_PRIMITIVES = [
    ("sliding_section", "Раздвижная секция", "wardrobe", 1800, 600, 2400, 0, 2),
    ("showcase", "Витрина", "upper_base", 800, 400, 2000, 1, 2),
    ("console", "Консоль", "table", 1000, 350, 800, 0, 0),
    ("niche", "Ниша", "open_unit", 600, 300, 600, 0, 0),
    ("decorative_panel", "Декоративная панель", "panel", 600, 18, 2400, 0, 0),
    ("custom_section", "Нестандартная секция", "open_unit", 800, 560, 720, 1, 1),
]


def _ranges(value: int, share: float = 0.15) -> list[int]:
    return [max(100, round(value * (1 - share))), round(value * (1 + share))]


def main() -> int:
    modules = []
    for key, spec in sorted(TEMPLATES.items()):
        modules.append(
            {
                "id": f"tpl:{key}",
                "title": spec.title,
                "functional_type": spec.module_type,
                "dimensions": {
                    "width_mm": spec.width_mm,
                    "depth_mm": spec.depth_mm,
                    "height_mm": spec.height_mm,
                },
                "ranges": {
                    "width_mm": _ranges(spec.width_mm),
                    "depth_mm": _ranges(spec.depth_mm),
                    "height_mm": _ranges(spec.height_mm),
                },
                "construction": dict(CONSTRUCTION_DEFAULT),
                "thickness_mm": 16,
                "shelves": spec.shelves,
                "partitions": 0,
                "facades": {"count": spec.doors, "type": "doors"},
                "drawers": {"count": spec.drawers},
                "back_wall": "ХДФ",
                "grain_direction": None,
                "edge_sides": ["front"],
                "hardware": {},
                "gaps_mm": {"facade": 2},
                "source": "parametric_templates",
                "confirmed": False,
                "assumptions": list(spec.assumptions)
                + ["внутреннее наполнение не подтверждено производством"],
                "needs_confirmation": True,
            }
        )

    for key, title, module_type, width, depth, height, shelves, doors in UNIVERSAL_PRIMITIVES:
        modules.append(
            {
                "id": f"prim:{key}",
                "title": title,
                "functional_type": module_type,
                "dimensions": {
                    "width_mm": width,
                    "depth_mm": depth,
                    "height_mm": height,
                },
                "ranges": {
                    "width_mm": _ranges(width),
                    "depth_mm": _ranges(depth),
                    "height_mm": _ranges(height),
                },
                "construction": dict(CONSTRUCTION_DEFAULT),
                "thickness_mm": 16,
                "shelves": shelves,
                "partitions": 0,
                "facades": {"count": doors, "type": "doors"},
                "drawers": {"count": 0},
                "back_wall": "ХДФ" if module_type not in {"panel", "open_unit"} else None,
                "grain_direction": None,
                "edge_sides": ["front"],
                "hardware": {},
                "gaps_mm": {"facade": 2},
                "source": "universal_primitives",
                "confirmed": False,
                "assumptions": ["универсальный примитив требует подтверждения технолога"],
                "needs_confirmation": True,
            }
        )

    reference = json.loads(        (ROOT / "tests" / "fixtures" / "technological_reference.json").read_text(
            encoding="utf-8"
        )
    )
    for product in reference.get("products", []) + reference.get(
        "additional_products", []
    ):
        module = product["module"]
        facades = module.get("facades") or {}
        drawers = module.get("drawers") or {}
        modules.append(
            {
                "id": f"ref:{product['id']}",
                "title": product["title"],
                "functional_type": module["type"],
                "dimensions": {
                    "width_mm": module["width"],
                    "depth_mm": module["depth"],
                    "height_mm": module["height"],
                },
                "ranges": {
                    "width_mm": _ranges(module["width"]),
                    "depth_mm": _ranges(module["depth"]),
                    "height_mm": _ranges(module["height"]),
                },
                "construction": dict(module.get("construction") or CONSTRUCTION_DEFAULT),
                "thickness_mm": 16,
                "shelves": int(module.get("shelves") or 0),
                "partitions": int(module.get("partitions") or 0),
                "facades": {"count": int(facades.get("count") or 0), "type": facades.get("type") or "doors"},
                "drawers": {"count": int(drawers.get("count") or 0)},
                "back_wall": "ХДФ",
                "grain_direction": None,
                "edge_sides": ["front"],
                "hardware": dict(product.get("hardware") or {}),
                "gaps_mm": {"facade": 2},
                "source": f"technological_reference:{product['id']}",
                "confirmed": True,
                "assumptions": [],
                "needs_confirmation": False,
            }
        )

    reconstructed = 0
    projects_path = ROOT / "temp" / "pro100_projects.json"
    if projects_path.exists():
        projects = json.loads(projects_path.read_text(encoding="utf-8-sig"))
        for project in projects:
            details = ROOT / str(project.get("path") or "") / "details.txt"
            if not details.exists():
                continue
            by_height: dict[int, list[tuple[int, int]]] = defaultdict(list)
            for raw in details.read_text(encoding="utf-8", errors="ignore").splitlines():
                parsed = parse_line(raw.lstrip("\ufeff"))
                if not parsed or abs(float(parsed.get("thickness") or 0) - 16) > 0.1:
                    continue
                width = int(parsed.get("width") or 0)
                height = int(parsed.get("height") or 0)
                quantity = max(1, int(parsed.get("quantity") or 1))
                if not (500 <= height <= 2600 and 200 <= width <= 1200):
                    continue
                for _ in range(quantity):
                    by_height[round(height / 10) * 10].append((width, height))
            if not by_height:
                continue
            cluster_height, panels = max(
                by_height.items(), key=lambda item: len(item[1])
            )
            if len(panels) < 4 or reconstructed >= 15:
                continue
            side_widths = [width for width, height in panels if width <= 700]
            depth = round(statistics.median(side_widths)) if side_widths else 560
            modules.append(
                {
                    "id": f"rec:{reconstructed + 1:02d}:{cluster_height}",
                    "title": f"Реконструированный корпус {cluster_height} мм",
                    "functional_type": "reconstructed_cabinet",
                    "dimensions": {
                        "width_mm": 600,
                        "depth_mm": depth,
                        "height_mm": cluster_height,
                    },
                    "ranges": {
                        "width_mm": [400, 1000],
                        "depth_mm": [300, 700],
                        "height_mm": [cluster_height - 50, cluster_height + 50],
                    },
                    "construction": dict(CONSTRUCTION_DEFAULT),
                    "thickness_mm": 16,
                    "shelves": 1,
                    "partitions": 0,
                    "facades": {"count": 1, "type": "doors"},
                    "drawers": {"count": 0},
                    "back_wall": "ХДФ",
                    "grain_direction": None,
                    "edge_sides": ["front"],
                    "hardware": {},
                    "gaps_mm": {"facade": 2},
                    "source": f"pro100_details:{project['folder']}",
                    "source_project": project["folder"],
                    "source_version": project.get("details_sha256"),
                    "panel_rows": project.get("panel_rows"),
                    "category": "reconstructed",
                    "confidence": "low",
                    "confirmed": False,
                    "assumptions": [
                        "группировка деталей по высоте, принадлежность к модулю неоднозначна",
                        "ширина 600 принята",
                        "требуется подтверждение технолога",
                    ],
                    "needs_confirmation": True,
                }
            )
            reconstructed += 1

    for item in modules:
        item.setdefault("parts", [])
        item.setdefault("coordinates", None)
        item.setdefault("relations", [])
        item.setdefault("connections", [])
        item.setdefault("joining", None)
        item.setdefault("image", None)
        item.setdefault("template_version", "2026-12-13")
        item.setdefault(
            "rules",
            {
                "roof": (item.get("construction") or {}).get("top_mode"),
                "bottom": (item.get("construction") or {}).get("top_mode"),
                "sides": "full_height",
            },
        )
        item.setdefault("back", item.get("back_wall"))
        item.setdefault("edge_thickness_mm", 0.8)
        item.setdefault(
            "status",
            "confirmed"
            if item.get("confirmed")
            else "reconstructed"
            if item.get("category") == "reconstructed"
            else "hypothesis",
        )

    payload = {
        "version": "2026-12-13",
        "count": len(modules),
        "confirmed": sum(1 for item in modules if item["confirmed"]),
        "reconstructed": reconstructed,
        "modules": modules,
    }
    Path("docs").mkdir(exist_ok=True)
    Path("docs/module_library_2026-12-13.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"count": payload["count"], "confirmed": payload["confirmed"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
