"""Фактическая B-реконструкция REAL-KITCHEN-02 из адаптированных модулей БАЗИС.

Сравнение идёт по реальным панелям B3D, а не по именам файлов. Никаких
подтверждений технолога здесь не создаётся: расхождения остаются открытыми.
"""

from __future__ import annotations

from collections import Counter
from typing import Any


def _short(value: Any) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ").casefold()


def _extents(panel: dict) -> tuple[float, float, float]:
    bounds = panel.get("bounds_mm") or {}
    if bounds.get("min") and bounds.get("max"):
        lo, hi = bounds["min"], bounds["max"]
        return (
            round(abs(float(hi[0]) - float(lo[0])), 2),
            round(abs(float(hi[1]) - float(lo[1])), 2),
            round(abs(float(hi[2]) - float(lo[2])), 2),
        )
    return (
        float(panel.get("w") or panel.get("width") or 0),
        float(panel.get("h") or panel.get("height") or 0),
        float(panel.get("t") or panel.get("thickness") or 0),
    )


def features(panels: list[dict]) -> dict:
    """Посчитать состав панелей: двери, полки, ящики, стекло, стенки."""
    names = [_short(panel.get("name")) for panel in panels]
    materials = [_short(panel.get("material")) for panel in panels]
    extents = [_extents(panel) for panel in panels]
    y_bounds = [
        float((panel.get("bounds_mm") or {}).get("min", [0, 0, 0])[1])
        for panel in panels
    ] + [
        float((panel.get("bounds_mm") or {}).get("max", [0, 0, 0])[1])
        for panel in panels
    ]
    y_min = min(y_bounds) if y_bounds else 0.0
    y_max = max(y_bounds) if y_bounds else 0.0
    module_height = y_max - y_min

    def horizontal(index: int) -> bool:
        return extents[index][1] <= extents[index][2] + 0.5

    def interior(index: int) -> bool:
        if module_height <= 0:
            return True
        box = panels[index].get("bounds_mm") or {}
        bounds = (box.get("min") or [0, 0, 0], box.get("max") or [0, 0, 0])
        center = (float(bounds[0][1]) + float(bounds[1][1])) / 2
        relative = (center - y_min) / module_height
        return 0.08 < relative < 0.92

    glass = [
        index for index, (name, material) in enumerate(zip(names, materials))
        if "стекл" in name or "стекл" in material
    ]
    solid_shelves = [
        index for index, name in enumerate(names)
        if ("полка" in name or ("стяжка" in name and horizontal(index)))
        and index not in glass and horizontal(index) and interior(index)
    ]
    expected_door = [
        index for index, name in enumerate(names)
        if ("дверь" in name or "барная" in name)
    ]
    false_fronts = [
        index for index, name in enumerate(names)
        if "фальш" in name
    ]
    drawer_fronts = [
        index for index, name in enumerate(names)
        if "фасад ящика" in name
    ]
    drawer_box = [
        index for index, name in enumerate(names)
        if "короб ящика" in name or "боковина ящика" in name
        or "дно ящика" in name or "зад ящика" in name
    ]
    backs = [
        index for index, (name, material) in enumerate(zip(names, materials))
        if "задняя стенка" in name or name.endswith(" стенка")
        or "лдвп" in material or "хдф" in material
    ]
    partitions = [
        index for index, name in enumerate(names)
        if "перегород" in name or "стойка" in name
    ]
    frames = [
        index for index, (name, material) in enumerate(zip(names, materials))
        if "алюмин" in name or "алюмин" in material or "рамка" in name
    ]
    countertops = [
        index for index, name in enumerate(names) if "столешница" in name
    ]
    plinths = [
        index for index, name in enumerate(names) if "цоколь" in name
    ]
    facade_thicknesses = sorted({
        round(float(panels[i].get("thickness") or panels[i].get("t") or 0), 1)
        for i, (name, material) in enumerate(zip(names, materials))
        if "фасад" in name or "фасад" in material or "мдф" in material
        or "evogloss" in material
    })
    return {
        "panels": len(panels),
        "doors": len(expected_door),
        "door_names": [names[i] for i in expected_door],
        "false_fronts": len(false_fronts),
        "drawer_fronts": len(drawer_fronts),
        "drawer_box_panels": len(drawer_box),
        "shelves": len(solid_shelves),
        "glass_panels": len(glass),
        "glass_shelves": sum(1 for i in glass if horizontal(i)),
        "glass_doors": sum(
            1 for i in glass
            if "дверь" in names[i] or "барная" in names[i]
        ),
        "aluminum_frames": len(frames),
        "backs": len(backs),
        "back_thicknesses": sorted({
            round(float(panels[i].get("thickness") or panels[i].get("t") or 0), 1)
            for i in backs
        }),
        "partitions": len(partitions),
        "countertops": len(countertops),
        "plinths": len(plinths),
        "materials": dict(Counter(materials)),
        "facade_thicknesses": facade_thicknesses,
    }


def compare_actual(
    manifest: dict,
    expected_tree: dict,
) -> dict:
    """Сравнить каждый фактический модуль B с объектами PRO100."""
    expected_by: dict[str, list[dict]] = {}
    for obj in expected_tree.get("objects") or []:
        expected_by.setdefault(str(obj.get("real_module")), []).append(obj)
    rows: list[dict] = []
    for module in manifest.get("modules") or []:
        module_id = str(
            module.get("real_module_id") or module.get("id")
        )
        panels = list(module.get("panels") or [])
        actual = features(panels)
        expected_panels = expected_by.get(module_id, [])
        expected = features(expected_panels)
        discrepancies: list[dict] = []

        def add(code: str, message: str, *, severity: str,
                expected_value: Any, actual_value: Any,
                discrepancies: list[dict] = discrepancies) -> None:
            discrepancies.append({
                "code": code,
                "severity": severity,
                "message": message,
                "expected": expected_value,
                "actual": actual_value,
            })

        if actual["doors"] != expected["doors"]:
            add(
                "door_count", "Число дверей не совпадает с PRO100",
                severity="blocking",
                expected_value=expected["doors"], actual_value=actual["doors"],
            )
        actual_shelves = actual["shelves"] + actual["glass_shelves"]
        expected_shelves = expected["shelves"] + expected["glass_shelves"]
        if actual_shelves != expected_shelves:
            add(
                "shelf_count", "Число внутренних полок не совпадает с PRO100",
                severity="blocking",
                expected_value=expected_shelves, actual_value=actual_shelves,
            )
        if actual["glass_panels"] != expected["glass_panels"]:
            add(
                "glass_panels", "Стекло/витринные детали не совпадают с PRO100",
                severity="blocking",
                expected_value=expected["glass_panels"],
                actual_value=actual["glass_panels"],
            )
        if actual["aluminum_frames"] != expected["aluminum_frames"]:
            add(
                "aluminum_frames", "Алюминиевая рамка витрины не совпадает",
                severity="blocking",
                expected_value=expected["aluminum_frames"],
                actual_value=actual["aluminum_frames"],
            )
        if actual["false_fronts"] != expected["false_fronts"]:
            add(
                "false_front", "Фальш-панель библиотеки отсутствует в PRO100",
                severity="warning",
                expected_value=expected["false_fronts"],
                actual_value=actual["false_fronts"],
            )
        if actual["drawer_fronts"] != expected["drawer_fronts"]:
            add(
                "drawer_fronts", "Число фасадов ящиков не совпадает",
                severity="blocking",
                expected_value=expected["drawer_fronts"],
                actual_value=actual["drawer_fronts"],
            )
        if (
            actual["drawer_box_panels"] != expected["drawer_box_panels"]
            and (expected["drawer_box_panels"] or actual["drawer_box_panels"])
        ):
            add(
                "drawer_box_construction",
                "Библиотечный ящик — готовый объект, а PRO100 ожидает "
                "панельную конструкцию Tandem",
                severity="blocking",
                expected_value=(
                    f"{expected['drawer_box_panels']} панелей Tandem "
                    "(боковины/дно/зад)"
                ),
                actual_value=(
                    f"{actual['drawer_box_panels']} объектов короба "
                    f"(тип/высота требуют выбора системы)"
                ),
            )
        if actual["backs"] != expected["backs"]:
            add(
                "back_count", "Число задних стенок не совпадает",
                severity="blocking",
                expected_value=expected["backs"], actual_value=actual["backs"],
            )
        if actual["backs"] and actual["back_thicknesses"] != [3.0]:
            add(
                "back_thickness",
                "Толщина задней стенки библиотеки отличается от ХДФ 3 мм",
                severity="warning",
                expected_value=[3.0], actual_value=actual["back_thicknesses"],
            )
        if (
            actual["facade_thicknesses"] and expected["facade_thicknesses"]
            and actual["facade_thicknesses"] != expected["facade_thicknesses"]
        ):
            add(
                "facade_thickness",
                "Толщина фасада библиотеки отличается от PRO100 "
                "(это альтернативная замена, не исходная спецификация)",
                severity="warning",
                expected_value=expected["facade_thicknesses"],
                actual_value=actual["facade_thicknesses"],
            )
        if actual["partitions"] != expected["partitions"]:
            add(
                "partitions", "Перегородки не совпадают с PRO100",
                severity="warning",
                expected_value=expected["partitions"],
                actual_value=actual["partitions"],
            )
        if module_id == "T1":
            roof = sum(
                1 for panel in expected_panels
                if "крыша над холодильником" in _short(panel.get("name"))
            )
            actual_roof = sum(
                1 for panel in panels
                if "крыша над холодильником" in _short(panel.get("name"))
            )
            if actual_roof != roof:
                add(
                    "fridge_roof",
                    "Не воспроизведена крыша над холодильником",
                    severity="blocking",
                    expected_value=roof, actual_value=actual_roof,
                )
            if actual["doors"] != 1:
                add(
                    "tall_door",
                    "Пенал должен иметь одну высокую дверь (подъёмную), "
                    "а не библиотечные распашные створки",
                    severity="blocking",
                    expected_value=1, actual_value=actual["doors"],
                )
        if module_id == "L2" and actual["doors"]:
            add(
                "oven_niche",
                "Библиотечный модуль 800 не имеет ниши духовки "
                "и содержит лишние двери/полку",
                severity="blocking",
                expected_value="0 дверей, 0 полок, ниша духовки",
                actual_value=(
                    f"{actual['doors']} двери, {actual['shelves']} полки"
                ),
            )
        if module_id == "L4" and actual["shelves"] != expected["shelves"]:
            add(
                "sink_shelf",
                "В библиотечной мойке отсутствует полка из PRO100",
                severity="blocking",
                expected_value=expected["shelves"],
                actual_value=actual["shelves"],
            )
        if module_id == "U1" or module_id == "U2":
            add(
                "glass_display",
                "Библиотечный верхний модуль — распашная ЛДСП-дверь; "
                "в PRO100 витрина со стеклянной дверью, 3 стеклянными "
                "полками и алюминиевой рамкой",
                severity="blocking",
                expected_value=(
                    "3 стеклянные полки + стеклянная дверь + 4 элемента рамки"
                ),
                actual_value=(
                    f"{actual['glass_shelves']} стеклянных полок, "
                    f"{actual['glass_doors']} стеклянных дверей, "
                    f"{actual['aluminum_frames']} элементов рамки"
                ),
            )
        if actual["countertops"]:
            add(
                "countertop_context",
                "В библиотечном модуле есть столешница 38 мм; в контуре "
                "мебели она является контекстом и не должна попадать в BOM",
                severity="warning",
                expected_value=0, actual_value=actual["countertops"],
            )
        if actual["plinths"]:
            add(
                "plinth_context",
                "В библиотечном модуле есть цоколь; принадлежность BOM "
                "нужно подтвердить",
                severity="warning",
                expected_value=0, actual_value=actual["plinths"],
            )
        if module.get("target_mm") and module.get("actual_mm"):
            for axis in ("width", "height", "depth"):
                target = float((module.get("target_mm") or {}).get(axis) or 0)
                actual_value = float((module.get("actual_mm") or {}).get(axis) or 0)
                if abs(target - actual_value) > 0.5:
                    add(
                        f"dimension_{axis}",
                        f"Размер {axis} отличается от целевого",
                        severity="blocking",
                        expected_value=target, actual_value=actual_value,
                    )
        rows.append({
            "id": module_id,
            "construction_id": module.get("construction_id"),
            "source_name": module.get("source_name"),
            "adapted_file": module.get("adapted_file"),
            "source_sha256": module.get("source_sha256"),
            "adapted_sha256": module.get("adapted_sha256"),
            "target_mm": module.get("target_mm"),
            "actual_mm": module.get("actual_mm"),
            "purpose": module.get("purpose"),
            "panel_count": actual["panels"],
            "expected": expected,
            "actual": actual,
            "discrepancies": discrepancies,
            "production_verified": False,
            "status": (
                "blocked" if any(
                    item["severity"] == "blocking"
                    for item in discrepancies
                ) else "needs_material_review" if discrepancies else "dimensionally_matched"
            ),
            "images": module.get("images") or {},
        })
    return {
        "project": "REAL-KITCHEN-02",
        "contour": "B_actual",
        "production_verified": False,
        "modules": rows,
        "summary": {
            "modules": len(rows),
            "blocked": sum(1 for row in rows if row["status"] == "blocked"),
            "needs_material_review": sum(
                1 for row in rows if row["status"] == "needs_material_review"
            ),
            "dimensionally_matched": sum(
                1 for row in rows if row["status"] == "dimensionally_matched"
            ),
        },
    }


def svg_panel_view(
    module: dict,
    *,
    view: str = "front_internal",
    width_px: int = 520,
    height_px: int = 380,
) -> str:
    """SVG-проекция фактических панелей B3D (без подмены картинкой)."""
    panels = list(module.get("panels") or [])
    module.get("target_mm") or {}
    if not panels:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" '
            f'height="{height_px}"><rect width="100%" height="100%" '
            'fill="#10151f"/><text x="20" y="40" fill="#fff">нет панелей</text></svg>'
        )

    def bounds(panel: dict) -> tuple[float, float, float, float]:
        box = panel.get("bounds_mm") or {}
        lo = box.get("min") or [panel.get("gx", 0), panel.get("gy", 0), panel.get("gz", 0)]
        hi = box.get("max") or [
            float(lo[0]) + float(panel.get("w") or 0),
            float(lo[1]) + float(panel.get("h") or 0),
            float(lo[2]) + float(panel.get("t") or 0),
        ]
        return float(lo[0]), float(lo[1]), float(lo[2]), float(hi[0]), float(hi[1]), float(hi[2])

    visible: list[tuple[dict, tuple]] = []
    for panel in panels:
        name = _short(panel.get("name"))
        if view == "front_internal" and (
            "дверь" in name or "фасад ящика" in name or "фальш" in name
            or "барная" in name or "столешница" in name or "цоколь" in name
        ):
            continue
        if view == "side_internal" and (
            "дверь" in name or "фасад ящика" in name or "фальш" in name
            or "барная" in name or "столешница" in name or "цоколь" in name
        ):
            continue
        visible.append((panel, bounds(panel)))

    if view == "side_internal":
        xs = [(z0, z1) for _, (_, _, z0, _, _, z1) in visible]
        ys = [(y0, y1) for _, (_, y0, _, _, y1, _) in visible]
        max_w = max((hi - lo for lo, hi in xs), default=1) or 1
        max_h = max((hi - lo for lo, hi in ys), default=1) or 1
        [(z0, z1, y0, y1) for _, (_, y0, z0, _, y1, z1) in visible]
        x_label, z_label = "глубина", "высота"
    else:
        xs = [(x0, x1) for _, (x0, _, _, x1, _, _) in visible]
        ys = [(y0, y1) for _, (_, y0, _, _, y1, _) in visible]
        max_w = max((hi - lo for lo, hi in xs), default=1) or 1
        max_h = max((hi - lo for lo, hi in ys), default=1) or 1
        [(x0, x1, y0, y1) for _, (x0, y0, _, x1, y1, _) in visible]
        x_label, z_label = "ширина", "высота"

    pad = 34.0
    scale = min(
        (width_px - 2 * pad) / max_w,
        (height_px - 90 - pad) / max_h,
    )
    colors = {
        "лдсп": "#d6b37a",
        "фасад": "#8fd3ff",
        "лдвп": "#9aa7b8",
        "хдф": "#9aa7b8",
        "столешница": "#5e6a7c",
        "короб": "#e5a35c",
    }
    parts = [
        (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" '
        f'height="{height_px}" viewBox="0 0 {width_px} {height_px}">'),
        '<rect width="100%" height="100%" fill="#10151f"/>',
        (f'<text x="16" y="24" fill="#e8eef8" font-family="Segoe UI, Arial" '
        f'font-size="14">{module.get("id", "B")} · {module.get("source_name", "")}</text>'),
    ]
    for panel, _ in sorted(
        visible,
        key=lambda item: (
            item[1][5] if view == "front_internal" else item[1][3],
            item[1][0] if view == "front_internal" else item[1][2],
        ),
    ):
        box = bounds(panel)
        if view == "side_internal":
            x0, _z0, y0, x1, _z1, y1 = box[2], box[2], box[1], box[5], box[5], box[4]
        else:
            x0, _z0, y0, x1, _z1, y1 = box[0], box[2], box[1], box[3], box[5], box[4]
        left = pad + (x0 - min(lo for lo, _ in xs)) * scale
        top = height_px - pad - (y1 - min(lo for lo, _ in ys)) * scale
        rect_w = max(1.2, (x1 - x0) * scale)
        rect_h = max(1.2, (y1 - y0) * scale)
        material = _short(panel.get("material"))
        color = "#c9a36b"
        for key, value in colors.items():
            if key in material:
                color = value
                break
        parts.append(
            f'<rect x="{left:.2f}" y="{top:.2f}" width="{rect_w:.2f}" '
            f'height="{rect_h:.2f}" fill="{color}" fill-opacity="0.84" '
            f'stroke="#1b2230" stroke-width="0.7">'
            f'<title>{_short(panel.get("name"))} · {_short(panel.get("material"))}</title>'
            '</rect>'
        )
    parts.append(
        f'<text x="{pad}" y="{height_px - 10}" fill="#aab6c8" '
        f'font-family="Segoe UI, Arial" font-size="11">'
        f'{view}: {x_label} × {z_label}; панелей: {len(visible)}'
        '</text></svg>'
    )
    return "".join(parts)


def connect_c_to_actual_b(
    normalized: dict,
    manifest: dict,
    comparison: dict,
    confirmations: dict[str, dict] | None = None,
    *,
    assembly_file: str = "b3d/REAL_KITCHEN_02_B_ACTUAL.b3d",
    estimate_file: str = "B_ACTUAL_ESTIMATE_2026-12-15.json",
) -> dict:
    """C → подтверждение менеджера → фактический адаптированный модуль B.

    Менеджер обязан явно указать ``confirmed_by`` и ``real_module_id``.
    Отсутствие подписи не обходится: строка остаётся ``needs_confirmation``.
    """
    confirmations = confirmations or {}
    actual_by_id = {
        str(row.get("id")): row for row in manifest.get("modules") or []
    }
    comparison_by_id = {
        str(row.get("id")): row for row in comparison.get("modules") or []
    }
    rows: list[dict] = []
    stage_status = {
        "recognition": "ok" if normalized.get("modules") else "empty",
        "manager_confirmation": "pending",
        "library_selection": "pending",
        "adaptation": "real_adapted_b3d_available",
        "assembly": "available_not_production_verified",
        "detailing": "available_panel_manifest",
        "procurement": "available_in_B_actual_estimate",
        "financial_core": "available_in_B_actual_estimate",
    }
    for index, module in enumerate(normalized.get("modules") or []):
        key = str(module.get("module_id") or module.get("id") or index)
        confirmation = confirmations.get(key) or confirmations.get(str(index)) or {}
        target_id = str(confirmation.get("real_module_id") or "")
        candidates = []
        for actual in actual_by_id.values():
            delta = sum(
                abs(
                    float((actual.get("target_mm") or {}).get(axis) or 0)
                    - float(module.get(axis) or 0)
                )
                for axis in ("width", "height", "depth")
            )
            candidates.append((delta, str(actual.get("id"))))
        candidates.sort()
        blocked: list[str] = []
        confirmed_by = str(confirmation.get("confirmed_by") or "").strip()
        if not confirmed_by or not target_id:
            blocked.append("manager_confirmation_required")
        if target_id and target_id not in actual_by_id:
            blocked.append("real_module_not_found")
        if confirmed_by and confirmed_by.casefold() in {"технолог", "pending", "test"}:
            blocked.append("nominal_reviewer_not_accepted")
        actual = actual_by_id.get(target_id)
        comparison_row = comparison_by_id.get(target_id) or {}
        if actual is not None:
            for axis in ("width", "height", "depth"):
                target_value = float((actual.get("target_mm") or {}).get(axis) or 0)
                recognized_value = float(module.get(axis) or 0)
                if abs(target_value - recognized_value) > 0.5:
                    blocked.append(f"recognized_{axis}_mismatch")
            if comparison_row.get("production_verified") is not False:
                blocked.append("production_verified_missing")
            if comparison_row.get("status") == "blocked":
                blocked.append("technologist_blocking_discrepancies")
        if not blocked:
            rows.append({
                "key": key,
                "recognized_type": module.get("type"),
                "confirmed_by": confirmed_by,
                "real_module_id": target_id,
                "library_module_id": actual.get("construction_id"),
                "adapted_file": actual.get("adapted_file"),
                "adapted_sha256": actual.get("adapted_sha256"),
                "source_sha256": actual.get("source_sha256"),
                "comparison_status": comparison_row.get("status"),
                "production_verified": False,
                "status": (
                    "selected_but_not_production_verified"
                    if comparison_row.get("status") != "blocked"
                    else "blocked_by_b_discrepancies"
                ),
                "blocking_reasons": list(
                    comparison_row.get("discrepancies") or []
                ),
            })
        else:
            rows.append({
                "key": key,
                "recognized_type": module.get("type"),
                "confirmed_by": confirmed_by or None,
                "real_module_id": target_id or None,
                "candidates": [
                    {"id": module_id, "dimension_delta": round(delta, 2)}
                    for delta, module_id in candidates[:3]
                ],
                "production_verified": False,
                "status": "needs_confirmation",
                "blocking_reasons": blocked,
            })
    if all(row["status"] == "selected_but_not_production_verified" for row in rows) and rows:
        stage_status["manager_confirmation"] = "confirmed"
        stage_status["library_selection"] = "selected"
        pipeline_status = "diagnostic_b_ready_not_production_verified"
    elif any(row["confirmed_by"] for row in rows):
        stage_status["manager_confirmation"] = "partial"
        stage_status["library_selection"] = "partial"
        pipeline_status = "needs_manager_or_technologist"
    else:
        pipeline_status = "needs_manager_confirmation"
    return {
        "project": "REAL-KITCHEN-02",
        "pipeline_status": pipeline_status,
        "production_verified": False,
        "stages": stage_status,
        "modules": rows,
        "assembly_file": assembly_file,
        "estimate_file": estimate_file,
        "blocking": (
            "ни один результат не является производственной приёмкой; "
            "подтверждение технолога не подменяется"
        ),
    }


__all__ = [
    "compare_actual",
    "connect_c_to_actual_b",
    "features",
    "svg_panel_view",
]
