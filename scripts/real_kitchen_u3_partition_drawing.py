"""Чертёж U3: перегородка, шесть петель и шесть посадочных планок.

Строится по фактическим панелям и листьям B3D из
``raw/final_all_modules.json``. Подписи технолога не подделываются:
в чертеже оставлены пустые поля для фактической приёмки.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Rectangle

LIBRARY = ROOT / "docs" / "bazis" / "working_library"
RAW = LIBRARY / "raw" / "final_all_modules.json"
SVG_PATH = LIBRARY / "U3_PARTITION_ACCEPTANCE_2026-12-15.svg"
PDF_PATH = LIBRARY / "U3_PARTITION_ACCEPTANCE_2026-12-15.pdf"
JSON_PATH = LIBRARY / "U3_PARTITION_ACCEPTANCE_2026-12-15.json"


def _center(bounds: dict) -> tuple[float, float, float]:
    lo, hi = bounds["min"], bounds["max"]
    return (
        round((lo[0] + hi[0]) / 2, 2),
        round((lo[1] + hi[1]) / 2, 2),
        round((lo[2] + hi[2]) / 2, 2),
    )


def collect() -> dict[str, Any]:
    raw = json.loads(RAW.read_text(encoding="utf-8"))["items"]["U3"]
    panels = raw["panels"]
    leaves = raw["leaves"]
    partition = next(
        p for p in panels if "Перегородка" in str(p.get("name"))
    )
    doors = sorted(
        (
            p for p in panels
            if "Дверь" in str(p.get("name"))
        ),
        key=lambda p: p["bounds"]["min"][0],
    )
    components = {
        "чашка": "Петля накладная, чашка петли",
        "ответная_планка": "Петля накладная, ответная планка",
        "плечо": "Петля накладная, плечо петли",
        "поворот": "Петля накладная, поворот",
    }
    hinges: dict[tuple[str, str], dict[str, dict]] = {}
    for leaf in leaves:
        name = str(leaf.get("name") or "")
        kind = next(
            (key for key, value in components.items() if value == name),
            None,
        )
        if kind is None:
            continue
        cx, cy, cz = _center(leaf["bounds"])
        if cx < 100:
            group = "левая_боковина"
        elif cx > 1000:
            group = "правая_боковина"
        elif 360 < cx < 430:
            group = "перегородка"
        else:
            group = "неизвестно"
        band = "нижняя" if cy < 360 else "верхняя"
        hinges.setdefault((group, band), {})[kind] = leaf

    rows = []
    id_by_group: dict[tuple[str, str], str] = {}
    ordered_groups = sorted(
        hinges,
        key=lambda key: (
            0 if key[1] == "нижняя" else 1,
            {"левая_боковина": 0, "перегородка": 1,
             "правая_боковина": 2}.get(key[0], 3),
        ),
    )
    for index, key in enumerate(ordered_groups, start=1):
        hinge_id = f"H{index}"
        id_by_group[key] = hinge_id
        parts = hinges[key]
        cup = parts.get("чашка")
        plate = parts.get("ответная_планка")
        if cup is None or plate is None:
            continue
        rows.append({
            "id": hinge_id,
            "side": key[0],
            "band": key[1],
            "door": (
                "левая" if key[0] == "левая_боковина"
                else "правая" if key[0] == "правая_боковина"
                else "средняя"
            ),
            "cup_center_mm": _center(cup["bounds"]),
            "plate_center_mm": _center(plate["bounds"]),
            "plate_bounds_mm": plate["bounds"],
            "components": sorted(parts),
            "all_components_present": set(parts) == set(components),
        })

    plate_rows = sorted(
        (
            {
                "id": row["id"],
                "side": row["side"],
                "center_mm": row["plate_center_mm"],
                "bounds_mm": row["plate_bounds_mm"],
            }
            for row in rows
        ),
        key=lambda item: item["id"],
    )
    holes = [
        {
            "diameter_mm": hole.get("diameter"),
            "depth_mm": hole.get("depth"),
            "global_mm": hole.get("position_global"),
            "direction": hole.get("direction_global"),
        }
        for hole in (partition.get("holes") or [])
    ]
    door_rows = [
        {
            "name": door.get("name"),
            "bounds_mm": door.get("bounds"),
        }
        for door in doors
    ]
    return {
        "project": "REAL-KITCHEN-02",
        "module": "U3",
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "pending_technologist_acceptance",
        "production_verified": False,
        "partition": {
            "bounds_mm": partition.get("bounds"),
            "size_mm": {
                "depth_z": round(
                    partition["bounds"]["max"][2]
                    - partition["bounds"]["min"][2], 2
                ),
                "height_y": round(
                    partition["bounds"]["max"][1]
                    - partition["bounds"]["min"][1], 2
                ),
                "thickness_x": round(
                    partition["bounds"]["max"][0]
                    - partition["bounds"]["min"][0], 2
                ),
            },
            "holes": holes,
        },
        "doors": door_rows,
        "hinges": rows,
        "plates": plate_rows,
        "counts": {
            "doors": len(doors),
            "hinges": len(rows),
            "plates": len(plate_rows),
            "partition_plates": sum(
                1 for row in plate_rows
                if row["side"] == "перегородка"
            ),
            "partition_holes": len(holes),
        },
        "source": {
            "raw": str(RAW.relative_to(ROOT)),
            "raw_sha256": hashlib.sha256(RAW.read_bytes()).hexdigest(),
            "b3d": "b3d/U3_v4.b3d",
            "b3d_sha256": hashlib.sha256(
                (LIBRARY / "b3d" / "U3_v4.b3d").read_bytes()
            ).hexdigest(),
        },
        "signature_fields": {
            "technologist": None,
            "manager": None,
            "note": "Поля не заполнены; подпись ставит технолог при приёмке.",
        },
    }


def draw(data: dict[str, Any]) -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    fig = plt.figure(figsize=(16.5, 11.7))
    fig.suptitle(
        "REAL-KITCHEN-02 · U3 · Перегородка, 6 петель и 6 посадочных планок",
        fontsize=15,
        fontweight="bold",
        y=0.975,
    )
    fig.text(
        0.5, 0.945,
        "Чертёж для фактической приёмки технологом · "
        "production_verified=false · подписи не проставлены",
        ha="center", fontsize=10, color="#8a1c1c",
    )

    # 1. Front elevation of U3.
    ax = fig.add_axes([0.04, 0.34, 0.50, 0.56])
    ax.set_title("Вид спереди: три створки, шесть петель (чашки) и планки",
                 fontsize=11, loc="left")
    ax.set_xlim(-90, 1190)
    ax.set_ylim(-90, 820)
    ax.set_aspect("equal")
    ax.add_patch(Rectangle((0, 0), 1100, 720, fill=False, lw=1.4,
                           edgecolor="#222"))
    part = data["partition"]["bounds_mm"]
    ax.add_patch(Rectangle(
        (part["min"][0], part["min"][1]),
        part["max"][0] - part["min"][0],
        part["max"][1] - part["min"][1],
        facecolor="#d9d9d9", edgecolor="#444", hatch="///", lw=1.1,
    ))
    for index, door in enumerate(data["doors"], start=1):
        b = door["bounds_mm"]
        ax.add_patch(Rectangle(
            (b["min"][0], b["min"][1]),
            b["max"][0] - b["min"][0],
            b["max"][1] - b["min"][1],
            fill=False, lw=0.9, edgecolor="#7a7a7a", ls="--",
        ))
        ax.text(
            (b["min"][0] + b["max"][0]) / 2, 35,
            f"Створка {index}", ha="center", fontsize=8, color="#555",
        )
    colors = {
        "левая_боковина": "#1f6feb",
        "перегородка": "#c2410c",
        "правая_боковина": "#15803d",
    }
    for hinge in data["hinges"]:
        cx, cy, _ = hinge["cup_center_mm"]
        px, py, _ = hinge["plate_center_mm"]
        color = colors.get(hinge["side"], "#333")
        ax.plot([px, cx], [py, cy], color=color, lw=1.1, alpha=0.75)
        ax.add_patch(Circle((cx, cy), 13, facecolor="white",
                            edgecolor=color, lw=1.3))
        ax.add_patch(Rectangle((px - 10, py - 25), 20, 50,
                               facecolor=color, alpha=0.20,
                               edgecolor=color, lw=1.0))
        ax.text(cx + 18, cy + 8, hinge["id"], fontsize=8, color=color,
                fontweight="bold")
        ax.text(px - 10, py - 45, "P" + hinge["id"][1:], fontsize=7,
                color=color)
    for y in (101.5, 618.5):
        ax.annotate(
            "", xy=(1120, y), xytext=(-70, y),
            arrowprops={"arrowstyle": "<->", "color": "#555", "lw": 0.7},
        )
        ax.text(-85, y, f"{y:g}", ha="right", va="center", fontsize=8)
    ax.text(
        550, -55,
        "Ширина 1100 мм; перегородка 16 мм (x=367…383), "
        "планки: 2 — левая боковина, 2 — перегородка, 2 — правая боковина",
        ha="center", fontsize=8,
    )
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)

    # 2. Partition face detail.
    ax2 = fig.add_axes([0.61, 0.34, 0.35, 0.56])
    ax2.set_title("Перегородка U3 (вид на пласть): 2 планки и 4 отверстия",
                  fontsize=11, loc="left")
    pb = data["partition"]["bounds_mm"]
    z0, y0 = pb["min"][2], pb["min"][1]
    width = pb["max"][2] - z0
    height = pb["max"][1] - y0
    ax2.set_xlim(-45, width + 60)
    ax2.set_ylim(-45, height + 45)
    ax2.set_aspect("equal")
    ax2.add_patch(Rectangle((0, 0), width, height, fill=False, lw=1.4))
    for plate in data["plates"]:
        if plate["side"] != "перегородка":
            continue
        b = plate["bounds_mm"]
        x = b["min"][2] - z0
        y = b["min"][1] - y0
        ax2.add_patch(Rectangle(
            (x, y), b["max"][2] - b["min"][2], b["max"][1] - b["min"][1],
            facecolor="#c2410c", alpha=0.18, edgecolor="#c2410c", lw=1.1,
        ))
        ax2.text(
            x + (b["max"][2] - b["min"][2]) / 2,
            y + (b["max"][1] - b["min"][1]) / 2,
            "P" + plate["id"][1:], ha="center", va="center", fontsize=8,
            color="#7c2d12", fontweight="bold",
        )
    for hole in data["partition"]["holes"]:
        p = hole["global_mm"]
        ax2.add_patch(Circle(
            (p[2] - z0, p[1] - y0), 2.2, facecolor="white",
            edgecolor="#111", lw=0.9,
        ))
    ax2.annotate(
        "37", xy=(width, 330), xytext=(width - 37, 330),
        arrowprops={"arrowstyle": "<->", "color": "#333", "lw": 0.7},
        ha="center", va="bottom", fontsize=8,
    )
    ax2.text(width - 18.5, 345, "37", ha="center", fontsize=8)
    ax2.annotate(
        "85,5", xy=(20, 85.5), xytext=(20, 20),
        arrowprops={"arrowstyle": "<->", "color": "#333", "lw": 0.7},
        ha="center", fontsize=8,
    )
    ax2.annotate(
        "85,5", xy=(20, height - 85.5), xytext=(20, height - 20),
        arrowprops={"arrowstyle": "<->", "color": "#333", "lw": 0.7},
        ha="center", fontsize=8,
    )
    ax2.text(
        width / 2, -32,
        "Паз 20…350 по Z; планки 40×50 мм; отверстия Ø3 на 32 мм",
        ha="center", fontsize=8,
    )
    ax2.set_xticks([])
    ax2.set_yticks([])
    for spine in ax2.spines.values():
        spine.set_visible(False)

    # 3. Table of hinges and plates.
    ax3 = fig.add_axes([0.04, 0.04, 0.92, 0.25])
    ax3.axis("off")
    ax3.set_title(
        "Расшифровка: 6 петель (H1…H6) и 6 посадочных планок (P1…P6)",
        fontsize=10, loc="left",
    )
    lines = [
        "H1–H6: чашки на створках; H1/H4 — левая боковина, "
        "H2/H5 — перегородка, H3/H6 — правая боковина.",
        "P1–P6: ответные планки; P2/P5 — на перегородке (x=383, "
        "y=101,5/618,5, z=313), остальные — на боковинах.",
    ]
    for hinge in data["hinges"]:
        cx, cy, cz = hinge["cup_center_mm"]
        px, py, pz = hinge["plate_center_mm"]
        lines.append(
            f"{hinge['id']} ({hinge['door']} створка): чашка "
            f"x={cx:g}, y={cy:g}, z={cz:g}; планка {hinge['side']} "
            f"x={px:g}, y={py:g}, z={pz:g}; "
            f"комплект={','.join(hinge['components'])}"
        )
    ax3.text(0, 0.95, "\n".join(lines), va="top", fontsize=7.3,
             family="DejaVu Sans", linespacing=1.35)

    fig.text(
        0.04, 0.018,
        "Технолог: ____________________   подпись: ____________   "
        "дата: ____________        "
        "Менеджер: ____________________   подпись: ____________",
        fontsize=8.5,
    )
    fig.text(
        0.04, 0.002,
        "Чертёж подготовлен автоматически по B3D U3_v4; "
        "фактическая приёмка и подпись технолога не выполнены.",
        fontsize=7, color="#555",
    )
    fig.savefig(SVG_PATH)
    fig.savefig(PDF_PATH)
    plt.close(fig)


def main() -> int:
    data = collect()
    JSON_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    draw(data)
    print(json.dumps({
        "counts": data["counts"],
        "svg": str(SVG_PATH.relative_to(ROOT)),
        "pdf": str(PDF_PATH.relative_to(ROOT)),
        "json": str(JSON_PATH.relative_to(ROOT)),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
