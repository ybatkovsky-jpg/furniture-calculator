"""Технологическая BOM из дерева БАЗИС (без цен)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path


def clean(value: object) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()


def main() -> int:
    tree = json.loads(Path("docs/bazis/tree_spec.json").read_text(encoding="utf-8"))
    rows: list[dict] = []
    for panel in tree.get("panels") or []:
        rows.append(
            {
                "kind": "PANEL",
                "name": clean(panel.get("name")),
                "qty": 1,
                "unit": "шт",
                "length_mm": panel.get("w"),
                "width_mm": panel.get("h"),
                "thickness_mm": panel.get("t"),
                "material": clean(panel.get("material")),
                "note": "",
            }
        )
    for edge in tree.get("edges") or []:
        rows.append(
            {
                "kind": "EDGE",
                "name": clean(edge.get("material")),
                "qty": 1,
                "unit": "м",
                "length_mm": edge.get("length_mm"),
                "width_mm": edge.get("width"),
                "thickness_mm": edge.get("thickness"),
                "material": clean(edge.get("material")),
                "note": f"панель: {edge.get('panel')}",
            }
        )
    for profile in tree.get("profiles") or []:
        rows.append(
            {
                "kind": "PROFILE",
                "name": clean(profile.get("name")),
                "qty": 1,
                "unit": "шт",
                "length_mm": None,
                "width_mm": None,
                "thickness_mm": profile.get("thickness"),
                "material": clean(profile.get("material")),
                "note": "профиль/хром",
            }
        )
    for group, kind in (
        ("hardware", "HARDWARE"),
        ("hinge_components", "HINGE_COMPONENT"),
        ("drawer_components", "DRAWER_COMPONENT"),
    ):
        for name, qty in (tree.get(group) or {}).items():
            rows.append(
                {
                    "kind": kind,
                    "name": clean(name),
                    "qty": qty,
                    "unit": "шт",
                    "length_mm": None,
                    "width_mm": None,
                    "thickness_mm": None,
                    "material": None,
                    "note": "количество по объектам, требует подтверждения",
                }
            )
    out = Path("docs/bazis/BOM_TREE.csv")
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    counts = Counter(row["kind"] for row in rows)
    edge_m = sum(float(row["length_mm"] or 0) for row in rows if row["kind"] == "EDGE") / 1000
    Path("docs/bazis/BOM_TREE.md").write_text(
        "# Технологическая BOM из дерева БАЗИС\n\n"
        + "\n".join(f"- {kind}: {count}" for kind, count in counts.items())
        + f"\n- Кромка: **{edge_m:.2f} м**\n\n"
        "Цены не подставлялись. Количество фурнитуры требует подтверждения.\n",
        encoding="utf-8",
    )
    print(json.dumps({"rows": len(rows), "counts": dict(counts), "edge_m": round(edge_m, 2)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
