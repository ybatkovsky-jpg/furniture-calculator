"""Технические требования Blum TANDEM plus BLUMOTION 560H (NL 500 мм).

Источники (проверены 2026-12-15):

* Blum «Каталог и руководство 2018/2019», стр. 471 — проектирование 560H:
  SKW = LW − 42 (+0/−1,5), SKL = NL − 10, NL + 3, монтажная линия 37 мм от
  дна корпуса, минимальная глубина NL + 3 мм;
* HPP «TANDEM locking runners brochure», стр. 15 — схема отверстий 560H:
  система крепежа 37/69/261 мм для NL 500, альтернативные позиции
  19/243/284 мм, отверстия 11 мм и 33 мм в задней стенке ящика;
* Easy Form Studio 2, «Concealed runners for wooden drawers» — для
  TANDEM 560H NL 500: отверстия Ø5 в боковинах корпуса на 37, 69, 261 мм
  от переднего торца ящика; в задней стенке два отверстия Ø6×10 мм на
  7 мм от внутренней стороны боковины и 11 мм выше нижнего ребра задней
  стенки; нижний ящик начинается на 14,5 мм выше дна корпуса, верхний —
  не выше 7 мм от верхней панели; дно ящика утоплено на 13 мм выше
  нижнего ребра боковины.

Здесь нет второго калькулятора: модуль только хранит проверенные
характеристики и проверяет геометрию/отверстия конкретного B3D-дерева.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

TANDEM_560H_NL500: dict[str, Any] = {
    "system": "Blum TANDEM plus BLUMOTION 560H, 30 кг, полное выдвижение",
    "manufacturer_article": "560H5000B",
    "nominal_length_mm": 500,
    "minimum_inner_depth_mm": 503,
    "drawer_length_mm": 490,
    "drawer_side_thickness_mm": [11.0, 16.0],
    "drawer_inner_width_formula": "LW - 42 (+0/-1.5)",
    "drawer_inner_width_tolerance_mm": [-1.5, 0.0],
    "side_gap_at_16mm_side_mm": 5.0,
    "base_recess_from_side_lower_edge_mm": 13.0,
    "lowest_drawer_side_above_cabinet_bottom_mm": 14.5,
    "top_drawer_side_below_top_panel_mm": 7.0,
    "runner_fixing_line_above_cabinet_bottom_mm": 37.0,
    "runner_fixing_line_above_base_underside_mm": 9.5,
    "runner_system_hole_offsets_from_box_front_mm": [37.0, 69.0, 261.0],
    "runner_alternative_positions_mm": [19.0, 243.0, 284.0],
    "runner_hole_diameter_mm": 5.0,
    "runner_hole_depth_mm": "на толщину боковины (сквозное в 16 мм)",
    "back_hole_diameter_mm": 6.0,
    "back_hole_depth_mm": 10.0,
    "back_hole_from_side_inner_face_mm": 7.0,
    "back_hole_above_back_lower_edge_mm": 11.0,
    "front_cutout_mm": None,
    "front_cutout_note": (
        "Вырез 55 мм нужен только для составного фасада из двух деталей; "
        "для цельного фасада L3 вырез не требуется."
    ),
    "sources": [
        "Blum. Каталог и руководство 2018/2019, стр. 471 (TANDEM plus 560H).",
        (
            "HPP. TANDEM locking runners brochure, стр. 15, "
            "Hole pattern 560H."
        ),
        (
            "Easy Form Studio 2. Concealed runners for wooden drawers: "
            "TANDEM 560H NL 500 — system screw holes 37/69/261, "
            "drawer back Ø6×10 at 7 mm / 11 mm."
        ),
    ],
}


def tandem_560h_nl500() -> dict[str, Any]:
    """Копия проверенной спецификации, чтобы вызывающий не менял эталон."""
    return deepcopy(TANDEM_560H_NL500)


def runner_side_hole_offsets() -> list[float]:
    return list(TANDEM_560H_NL500["runner_system_hole_offsets_from_box_front_mm"])


def expected_side_holes(
    *,
    drawer_base_underside_y_mm: float,
    box_front_z_mm: float,
    side_inner_x_mm: float,
    side: str,
) -> list[dict[str, float | str]]:
    """Монтажные отверстия направляющей на боковине корпуса.

    ``side`` — "left" (внутренняя грань левой боковины, отверстие входит
    в −X) или "right" (внутренняя грань правой боковины, входит в +X).
    """
    if side not in {"left", "right"}:
        raise ValueError("side должен быть left или right")
    fixing_y = (
        drawer_base_underside_y_mm
        + float(TANDEM_560H_NL500["runner_fixing_line_above_base_underside_mm"])
    )
    direction = -1.0 if side == "left" else 1.0
    return [
        {
            "x_mm": float(side_inner_x_mm),
            "y_mm": fixing_y,
            "z_mm": float(box_front_z_mm) - offset,
            "direction": [direction, 0.0, 0.0],
            "diameter_mm": float(
                TANDEM_560H_NL500["runner_hole_diameter_mm"]
            ),
            "kind": "tandem_runner_side",
            "offset_from_box_front_mm": offset,
        }
        for offset in runner_side_hole_offsets()
    ]


def expected_back_holes(
    *,
    back_lower_edge_y_mm: float,
    back_rear_face_z_mm: float,
    inner_left_x_mm: float,
    inner_right_x_mm: float,
) -> list[dict[str, Any]]:
    """Два отверстия Ø6×10 в задней стенке ящика для задних крюков."""
    spec = TANDEM_560H_NL500
    edge = float(spec["back_hole_from_side_inner_face_mm"])
    y = float(back_lower_edge_y_mm) + float(
        spec["back_hole_above_back_lower_edge_mm"]
    )
    return [
        {
            "x_mm": float(inner_left_x_mm) + edge,
            "y_mm": y,
            "z_mm": float(back_rear_face_z_mm),
            "direction": [0.0, 0.0, 1.0],
            "diameter_mm": float(spec["back_hole_diameter_mm"]),
            "depth_mm": float(spec["back_hole_depth_mm"]),
            "kind": "tandem_runner_back",
            "side": "left",
        },
        {
            "x_mm": float(inner_right_x_mm) - edge,
            "y_mm": y,
            "z_mm": float(back_rear_face_z_mm),
            "direction": [0.0, 0.0, 1.0],
            "diameter_mm": float(spec["back_hole_diameter_mm"]),
            "depth_mm": float(spec["back_hole_depth_mm"]),
            "kind": "tandem_runner_back",
            "side": "right",
        },
    ]


def _bounds(panel: dict) -> tuple[float, float, float, float, float, float]:
    box = panel.get("bounds") or {}
    lo = box.get("min") or [0, 0, 0]
    hi = box.get("max") or [0, 0, 0]
    return (
        float(lo[0]), float(lo[1]), float(lo[2]),
        float(hi[0]), float(hi[1]), float(hi[2]),
    )


def _name(panel: dict) -> str:
    return str(panel.get("name") or "").casefold()


def _is_drawer_side(panel: dict) -> bool:
    name = _name(panel)
    return "короб ящика" in name and "боковина" in name


def _is_drawer_bottom(panel: dict) -> bool:
    name = _name(panel)
    return "короб ящика" in name and "дно" in name


def _is_drawer_back(panel: dict) -> bool:
    name = _name(panel)
    return "короб ящика" in name and (
        "задняя" in name or "back" in name
    )


def _hole_matches(
    hole: dict, expected: dict[str, float | str], tolerance: float = 0.5
) -> bool:
    def pos(value: Any) -> list[float]:
        if isinstance(value, dict):
            return [float(value.get("x", 0)), float(value.get("y", 0)),
                    float(value.get("z", 0))]
        if isinstance(value, (list, tuple)) and len(value) == 3:
            return [float(value[0]), float(value[1]), float(value[2])]
        return [0.0, 0.0, 0.0]

    got = pos(hole.get("position_global"))
    want = [expected["x_mm"], expected["y_mm"], expected["z_mm"]]
    if any(abs(a - b) > tolerance for a, b in zip(got, want)):
        return False
    diameter = hole.get("diameter")
    return diameter is not None and abs(float(diameter) - float(
        expected["diameter_mm"]
    )) <= 0.2


def tandem_clearance_report(
    panels: list[dict],
    *,
    cabinet_bottom_y_mm: float,
    cabinet_top_y_mm: float,
    cabinet_left_x_mm: float,
    cabinet_right_x_mm: float,
    cabinet_front_z_mm: float,
    back_panel_front_z_mm: float,
    drawer_count: int = 4,
) -> dict[str, Any]:
    """Проверить четыре ящика TANDEM 500 по фактической геометрии B3D.

    Вход — панели из выгрузки ``real_kitchen_drilling_inspect`` (bounds в
    глобальных координатах, holes — уже привязанные к панели отверстия).
    """
    spec = TANDEM_560H_NL500
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    sides = sorted(
        [p for p in panels if _is_drawer_side(p)],
        key=lambda p: _bounds(p)[2],
    )
    bottoms = sorted(
        [p for p in panels if _is_drawer_bottom(p)],
        key=lambda p: _bounds(p)[1],
    )
    backs = sorted(
        [p for p in panels if _is_drawer_back(p)],
        key=lambda p: _bounds(p)[1],
    )

    inner_width = float(cabinet_right_x_mm) - float(cabinet_left_x_mm)
    inner_depth = float(cabinet_front_z_mm) - float(back_panel_front_z_mm)
    checks.append({
        "name": "inner_depth",
        "ok": inner_depth + 1e-6 >= float(spec["minimum_inner_depth_mm"]),
        "actual_mm": round(inner_depth, 2),
        "required_min_mm": spec["minimum_inner_depth_mm"],
    })
    checks.append({
        "name": "drawer_count",
        "ok": len(sides) == drawer_count * 2
        and len(bottoms) == drawer_count and len(backs) == drawer_count,
        "sides": len(sides),
        "bottoms": len(bottoms),
        "backs": len(backs),
    })
    if len(sides) != drawer_count * 2 or len(bottoms) != drawer_count:
        issues.append({
            "code": "tandem_drawer_panels_missing",
            "message": "Не найдены четыре полных короба ящиков TANDEM 500.",
        })

    drawer_rows = []
    # Группируем боковины по нижней границе в пары left/right.
    by_y: dict[round, list[dict]] = {}
    for side in sides:
        by_y.setdefault(round(_bounds(side)[1], 1), []).append(side)
    for y_key in sorted(by_y):
        pair = sorted(by_y[y_key], key=lambda p: _bounds(p)[0])
        if len(pair) < 2:
            continue
        left, right = pair[0], pair[-1]
        lb = _bounds(left)
        rb = _bounds(right)
        side_length = lb[5] - lb[2]
        side_height = lb[4] - lb[1]
        side_thickness = lb[3] - lb[0]
        inner_left = lb[3]
        inner_right = rb[0]
        inner_width_box = inner_right - inner_left
        bottom = next(
            (
                p for p in bottoms
                if abs(_bounds(p)[1] - (lb[1] + float(
                    spec["base_recess_from_side_lower_edge_mm"]
                ))) <= 1.0
            ),
            None,
        )
        base_underside = _bounds(bottom)[1] if bottom else None
        base_recess = (
            base_underside - lb[1] if base_underside is not None else None
        )
        expected_inner = inner_width - 42.0
        row = {
            "side_lower_y_mm": round(lb[1], 2),
            "side_upper_y_mm": round(lb[4], 2),
            "inner_left_x_mm": round(inner_left, 2),
            "inner_right_x_mm": round(inner_right, 2),
            "side_length_z_mm": round(side_length, 2),
            "side_height_mm": round(side_height, 2),
            "side_thickness_mm": round(side_thickness, 2),
            "inner_width_mm": round(inner_width_box, 2),
            "inner_width_nominal_mm": round(expected_inner, 2),
            "base_underside_y_mm": round(base_underside, 2)
            if base_underside is not None else None,
            "base_recess_mm": round(base_recess, 2)
            if base_recess is not None else None,
        }
        row["checks"] = {
            "side_length": abs(side_length - float(spec["drawer_length_mm"])) <= 0.5,
            "side_thickness": float(spec["drawer_side_thickness_mm"][0])
            - 0.05 <= side_thickness <= float(
                spec["drawer_side_thickness_mm"][1]
            ) + 0.05,
            "inner_width": expected_inner + float(
                spec["drawer_inner_width_tolerance_mm"][0]
            ) - 0.01 <= inner_width_box <= expected_inner
            + float(spec["drawer_inner_width_tolerance_mm"][1]) + 0.01,
            "base_recess": base_recess is not None and abs(
                base_recess - float(spec["base_recess_from_side_lower_edge_mm"])
            ) <= 0.5,
        }
        drawer_rows.append(row)

    if drawer_rows:
        bottoms_y = sorted(row["side_lower_y_mm"] for row in drawer_rows)
        lowest_above_bottom = bottoms_y[0] - float(cabinet_bottom_y_mm)
        top_below = float(cabinet_top_y_mm) - max(
            row["side_upper_y_mm"] for row in drawer_rows
        )
        checks.append({
            "name": "lowest_drawer_clearance",
            "ok": lowest_above_bottom
            >= float(spec["lowest_drawer_side_above_cabinet_bottom_mm"]) - 0.1,
            "actual_mm": round(lowest_above_bottom, 2),
            "required_min_mm": spec[
                "lowest_drawer_side_above_cabinet_bottom_mm"
            ],
        })
        checks.append({
            "name": "top_drawer_clearance",
            "ok": top_below
            >= float(spec["top_drawer_side_below_top_panel_mm"]) - 0.1,
            "actual_mm": round(top_below, 2),
            "required_min_mm": spec["top_drawer_side_below_top_panel_mm"],
        })
    for row in drawer_rows:
        for name, ok in row["checks"].items():
            checks.append({
                "name": f"drawer_{row['side_lower_y_mm']}_{name}",
                "ok": bool(ok),
                "detail": row,
            })

    # Отверстия на левой/правой стенке корпуса и в задних стенках ящиков.
    side_panels = [
        p for p in panels
        if _name(p) and (
            "бок лв" in _name(p) or "бок пр" in _name(p)
        ) and "короб" not in _name(p)
    ]
    side_hole_expected = []
    for row in drawer_rows:
        base = row["base_underside_y_mm"]
        if base is None:
            continue
        for side, inner_x in (("left", float(cabinet_left_x_mm)), ("right", float(cabinet_right_x_mm))):
            side_hole_expected.extend(expected_side_holes(
                drawer_base_underside_y_mm=base,
                box_front_z_mm=float(cabinet_front_z_mm),
                side_inner_x_mm=inner_x,
                side=side,
            ))
    side_holes_found = [
        hole
        for p in side_panels
        for hole in (p.get("holes") or [])
    ]
    missing_side = [
        e for e in side_hole_expected
        if not any(_hole_matches(h, e) for h in side_holes_found)
    ]
    checks.append({
        "name": "side_mounting_holes",
        "ok": bool(side_hole_expected) and not missing_side,
        "expected": len(side_hole_expected),
        "found": len(side_hole_expected) - len(missing_side),
        "missing": missing_side[:8],
    })
    if missing_side:
        issues.append({
            "code": "tandem_side_holes_missing",
            "message": (
                f"В боковинах корпуса не найдено {len(missing_side)} из "
                f"{len(side_hole_expected)} монтажных отверстий TANDEM 500."
            ),
            "missing": missing_side[:8],
        })

    back_expected = []
    for row in drawer_rows:
        base = row["base_underside_y_mm"]
        if base is None:
            continue
        matching_backs = [
            p for p in backs
            if abs(_bounds(p)[1] - row["side_lower_y_mm"]) <= 0.5
        ]
        if not matching_backs:
            continue
        bb = _bounds(matching_backs[0])
        back_expected.extend(expected_back_holes(
            back_lower_edge_y_mm=bb[1],
            back_rear_face_z_mm=bb[2],
            inner_left_x_mm=row["inner_left_x_mm"],
            inner_right_x_mm=row["inner_right_x_mm"],
        ))
    back_holes_found = [
        hole for p in backs for hole in (p.get("holes") or [])
    ]
    missing_back = [
        e for e in back_expected
        if not any(_hole_matches(h, e) for h in back_holes_found)
    ]
    checks.append({
        "name": "back_panel_holes",
        "ok": bool(back_expected) and not missing_back,
        "expected": len(back_expected),
        "found": len(back_expected) - len(missing_back),
        "missing": missing_back[:8],
    })
    if missing_back:
        issues.append({
            "code": "tandem_back_holes_missing",
            "message": (
                f"В задних стенках ящиков не найдено {len(missing_back)} из "
                f"{len(back_expected)} отверстий Ø6×10 под крюки TANDEM 500."
            ),
            "missing": missing_back[:8],
        })

    sides_with_holes = [
        p for p in side_panels if p.get("holes")
    ]
    return {
        "spec": "Blum TANDEM plus BLUMOTION 560H NL 500",
        "drawer_count": len(drawer_rows),
        "drawers": drawer_rows,
        "checks": checks,
        "issues": issues,
        "ok": all(item["ok"] for item in checks),
        "side_panels_with_holes": len(sides_with_holes),
    }
