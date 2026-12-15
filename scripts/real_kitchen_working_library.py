"""Собрать рабочую библиотеку L1/U1 через действующий прайс и финядро."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_library_visual import render_order_svg
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    append_journal,
    combined_library_spec,
    evaluate_library_spec,
    hash_sha256,
    library_alternative_matches,
    library_alternative_materials,
    library_catalog_with_alternatives,
    library_price_matches,
    library_tree_to_spec,
    load_library,
    save_library,
)
from app.services.pricing_policy import load_policy_from_sqlite

RAW = LIBRARY_DIR / "raw" / "final_all_modules.json"
B3D_DIR = LIBRARY_DIR / "b3d"
DB_PATH = ROOT / "data" / "furniture.db"

TARGETS = {
    "L1": {
        "title": "L1 — нижняя база 700×820×560, 2 двери, 1 полка",
        "type": "lower_base",
        "dimensions": {"width": 700, "height": 820, "depth": 560},
        "source": {
            "name": "ШН720х550х700-СП8-2Д-1П",
            "operation": "проверенный resize глубины +10 мм (550→560), "
            "снята столешница, корпус Lamarty 16, двери F/18 18 мм",
        },
        "deviations": [
            ("Библиотечная конструкция имеет две верхние планки и цоколь; "
            "в PRO100 L1 — сплошная крыша без цоколя. Цоколь оставлен "
            "частью библиотечной базы, столешница удалена как контекст."),
            ("Задняя стенка библиотеки приведена к ХДФ 3 мм (ЛДВП 3 мм); "
             "в PRO100 — ХДФ 3 мм. Толщина панели и закупочный материал "
             "совпадают; паз сохранён штатный."),
            ("Библиотечная петля PS0 заменяется коммерческой Hettich по "
            "PriceMatch; ручка RS/96 — на Ручку торцевую."),
        ],
    },
    "U1": {
        "title": "U1 — стеклянная витрина 700×720×350, 1 дверь, 3 полки",
        "type": "upper_glass",
        "dimensions": {"width": 700, "height": 720, "depth": 350},
        "source": {
            "name": "ШВ720х300х700-СП8-2Д-1П",
            "operation": "resize глубины +50 мм (300→350); удалены две "
            "распашные створки и полка ЛДСП; добавлена витринная дверь "
            "18 мм с профилем 108 и 3 стеклянные полки 5 мм",
        },
        "deviations": [
            ("Дверь собрана из библиотечного фрагмента Фасад 18мм, "
            "1ДВ-ФН, профиль: рама 18 мм + стекло 4 мм + профиль 108. "
            "В PRO100 U1 — стекло 5 мм и алюминиевая рамка 18 мм."),
            ("Внешняя панель витринной двери 691×711 мм; целевой контур "
            "PRO100 694×714 мм — разница 3 мм по периметру фрагмента."),
            ("В библиотечной базе сохранён профиль-ручка KB93; в PRO100 "
            "использован профиль GOLA. Это вариант библиотечной сборки."),
            ("Задняя стенка приведена к ХДФ 3 мм (ЛДВП 3 мм); правая пара "
             "петель удалена вместе с правой створкой."),
        ],
    },
    "U2": {
        "title": "U2 — стеклянная витрина 900×720×350, 1 дверь, 3 полки",
        "type": "upper_glass",
        "dimensions": {"width": 900, "height": 720, "depth": 350},
        "source": {
            "name": "ШВ720х300х900-СП8-2Д-1П",
            "operation": "глубина 300→350 ElasticResize; створки и полка "
            "ЛДСП заменены витринной дверью 18 мм и 3 стеклянными полками",
        },
        "deviations": [
            ("Повторён принятый рецепт U1: библиотечный корпус + витринная "
            "дверь Фасад 18мм, 1ДВ-ФН, профиль + три стеклянные полки 5 мм."),
            ("Панель двери 891×711 мм; профиль-ручка KB93 сохранён как в "
             "библиотечной базе. Сверловка читается из соединений БАЗИС "
             "(TFastener.Holes), а не из Panel.Holes."),
        ],
    },
    "U3": {
        "title": "U3 — верхний шкаф 1100×720×350, 3 двери",
        "type": "upper",
        "dimensions": {"width": 1100, "height": 720, "depth": 350},
        "source": {
            "name": "ШВ720х300х900-СП8-2Д-1П (композиция)",
            "operation": "корпус U3_body350 шириной 1100; две библиотечные "
            "створки заменены тремя дверями из фрагмента Фасад 18мм, "
            "Дверь лв, накладная -3-3",
        },
        "deviations": [
            ("Третья створка добавлена панелью из библиотечного фрагмента. "
             "Добавлена вторая группа из двух накладных петель: 3 створки × "
             "2 петли = 6 комплектов; 6 чашек подтверждены количеством "
             "листьев петель и сверловкой дверей."),
            ("Для посадочных планок средней створки добавлена вертикальная "
             "перегородка 16 мм (x=367…383, y=16…704, z=20…350). Полка "
             "укорочена до правой секции (x=383…1083), чтобы не пересекать "
             "перегородку. В PRO100 перегородка не заявлена — это принятое "
             "конструктивное решение, требующее подтверждения технолога."),
        ],
        "technology_blockers": [
            {
                "code": "u3_partition_for_middle_hinges",
                "severity": "blocking",
                "message": "Перегородка для крепления средней створки и "
                           "укороченная полка добавлены как конструктивное "
                           "решение; требуется технологическое подтверждение.",
            },
        ],
    },
    "L2": {
        "title": "L2 — база под духовку 800×820×560, без дверей",
        "type": "lower_oven",
        "dimensions": {"width": 800, "height": 820, "depth": 560},
        "source": {
            "name": "ШН720х550х800-СП8-2Д-1П",
            "operation": "сняты двери, петли и столешница; полка оставлена "
            "как библиотечная опорная полка ниши духовки",
        },
        "deviations": [
            ("Духовка не моделируется и не входит в библиотечный B3D; "
            "ниша подготовлена из библиотечного корпуса, дверцы удалены."),
        ],
    },
    "L3": {
        "title": "L3 — база с 4 ящиками 600×820×560",
        "type": "lower_drawers",
        "dimensions": {"width": 600, "height": 820, "depth": 560},
        "source": {
            "name": "ШН720х550х600-СП8-Ящики-4ящ",
            "operation": "снята столешница; корпус удлинён с 550 до 560 мм; "
            "8 упрощённых объектов KB/120 заменены на 16 панелей четырёх "
            "коробов (2 боковины + дно + задняя на ящик); добавлена "
            "покупная система Tandem 500 на четыре ящика",
        },
        "deviations": [
            ("Глубина корпуса исправлена до 560 мм: боковины и дно "
             "удлинены, передние планки, цоколь и группа «Мультисекция 4х180» "
             "перенесены на 10 мм. Панели коробов сохраняют габариты "
             "библиотечных коробов H120 (высота 120, глубина 500)."),
            ("В PRO100 первично 4 короба Tandem 526 мм с высотой боковины "
             "230 мм; четыре таких короба не помещаются в один корпус 720. "
             "Принята панельная конструкция четырёх коробов H120 и "
             "коммерческие направляющие Tandem 500. Монтаж/фрезеровка "
             "направляющих в B3D не смоделированы и требуют технолога."),
        ],
        "technology_blockers": [
            {
                "code": "tandem_guides_milling_unverified",
                "severity": "blocking",
                "message": "Направляющие Tandem 500 добавлены как покупная "
                           "система; фрезеровка/сверловка под них в B3D не "
                           "смоделирована, требуется технологическое "
                           "подтверждение.",
            },
        ],
    },
    "L4": {
        "title": "L4 — база под мойку 1000×820×560, 2 двери",
        "type": "lower_sink",
        "dimensions": {"width": 1000, "height": 820, "depth": 560},
        "source": {
            "name": "ШН720х550х800-СП8-2Д-мойка",
            "operation": "библиотечная мойка расширена до 1000 мм; "
            "столешница снята; двери и корпус сохранены",
        },
        "deviations": [
            ("Конструкция получена расширением библиотечной 800-мойки до "
            "1000 мм; чаша мойки и столешница не входят в библиотечный B3D."),
        ],
    },
    "T1": {
        "title": "T1 — высокий блок холодильника 700×2470×600, 1 дверь",
        "type": "tall_fridge",
        "dimensions": {"width": 700, "height": 2470, "depth": 600},
        "source": {
            "name": "ШП2540х550х700-СП8-Шкаф-2Д-1Д",
            "operation": "высота -70, глубина +50; две библиотечные дверцы "
            "заменены одной полноширинной дверью из фрагмента ШП Фасад "
            "18мм, Дверь лв; правая группа петель удалена",
        },
        "deviations": [
            ("Одна дверь 697×2367 мм из библиотечного фрагмента; "
            "левая группа петель сохранена, правая удалена."),
        ],
    },
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stable_snapshot_config(config: dict) -> dict:
    """Убрать метку времени Estimate, чтобы хеш снимка был воспроизводимым."""
    payload = json.loads(json.dumps(config, ensure_ascii=False, default=str))
    estimate = payload.get("estimate")
    if isinstance(estimate, str):
        payload["estimate"] = re.sub(
            r", created_at='[^']*'", "", estimate,
        )
    return payload


def _bounds(panels: list[dict]) -> dict:
    boxes = [p["bounds"] for p in panels if p.get("bounds")]
    lo = [min(box["min"][i] for box in boxes) for i in range(3)]
    hi = [max(box["max"][i] for box in boxes) for i in range(3)]
    side_depth = max(
        (
            float(p.get("w") or 0)
            for p in panels
            if "бок" in str(p.get("name") or "").casefold()
        ),
        default=0.0,
    )
    return {
        "width": round(hi[0] - lo[0], 2),
        "height": round(hi[1] - lo[1], 2),
        "depth": round(side_depth, 2),
        "model_bounds": {"min": lo, "max": hi},
    }


def _feature_counts(panels: list[dict], leaves: list[dict]) -> dict:
    doors = sum(
        1 for p in panels
        if "дверь" in str(p.get("name") or "").casefold()
        or "витрина" in str(p.get("name") or "").casefold()
    )
    glass = sum(
        1 for p in panels if "gls/" in str(p.get("material") or "").casefold()
    )
    glass_shelves = sum(
        1 for p in panels
        if "полка-стекло" in str(p.get("name") or "").casefold()
    )
    profiles = sum(
        1 for p in panels
        if "ppg108g" in str(p.get("material") or "").casefold()
    )
    backs = sum(
        1 for p in panels if "ldvp/" in str(p.get("material") or "").casefold()
    )
    solid_shelves = sum(
        1 for p in panels
        if "полка" in str(p.get("name") or "").casefold()
        and "стекло" not in str(p.get("name") or "").casefold()
    )
    leaf_names = [
        " ".join(str(x.get("name") or "").replace("\r", " ").split())
        for x in leaves
    ]
    return {
        "doors": doors,
        "drawers": sum(
            1 for p in panels
            if "фасад ящика" in str(p.get("name") or "").casefold()
        ),
        "drawer_box_panels": sum(
            1 for p in panels
            if "короб ящика" in str(p.get("name") or "").casefold()
            and "ldsp/" in str(p.get("material") or "").casefold()
        ),
        "partitions": sum(
            1 for p in panels
            if "перегородка" in str(p.get("name") or "").casefold()
        ),
        "shelves": solid_shelves,
        "glass_shelves": glass_shelves,
        "glass_panels": glass,
        "profiles_108": profiles,
        "backs": backs,
        "hinge_sets": leaf_names.count("Петля накладная, чашка петли"),
        "glass_holders": leaf_names.count("Полкодержатель стекло PG-D5x9"),
    }


def _remarks(row: dict) -> list[dict]:
    remarks = []
    seen = set()
    for item in row.get("missing") or []:
        source = str(item.get("source") or "")
        key = (source, item.get("reason"))
        if key in seen:
            continue
        seen.add(key)
        remarks.append({
            "code": "missing_commercial_price",
            "severity": "blocking",
            "source": source,
            "reason": item.get("reason"),
            "category": item.get("category"),
            "message": "В действующем прайсе нет подтверждённой позиции; "
                       "цена БАЗИС не подставляется.",
        })
    for item in row.get("unverified_quantities") or []:
        remarks.append({
            "code": "quantity_unverified",
            "severity": "blocking",
            "source": item.get("source"),
            "reason": item.get("reason"),
            "message": "Количество не подтверждено технологом.",
        })
    for assignment in row.get("assignments") or []:
        if assignment.get("characteristic_note"):
            remarks.append({
                "code": "characteristic_mismatch",
                "severity": "blocking",
                "source": assignment.get("source"),
                "message": assignment["characteristic_note"],
                "design_thickness_mm": assignment.get("design_thickness_mm"),
                "price_thickness_mm": assignment.get("price_thickness_mm"),
            })
    return remarks


def _record(
    module_id: str,
    tree: dict,
    *,
    catalog: dict,
    policy,
    at: str,
) -> dict:
    spec = library_tree_to_spec(
        tree, module_id, project_name="REAL-KITCHEN-02"
    )
    row = evaluate_library_spec(
        spec, catalog=catalog, policy=policy, tier_key="base",
        matches=library_price_matches(), job_id=f"working-library-{module_id}",
    )
    b3d_path = B3D_DIR / f"{module_id}_v6.b3d"
    b3d_sha = _sha(b3d_path)
    dims = _bounds(tree.get("panels") or [])
    features = _feature_counts(
        tree.get("panels") or [], tree.get("leaves") or []
    )
    target = TARGETS[module_id]
    expected = {
        "L1": {
            "doors": 2, "shelves": 1, "glass_shelves": 0,
            "backs": 1, "hinge_sets": 4, "drawers": 0,
        },
        "L2": {
            "doors": 0, "shelves": 1, "backs": 1,
            "hinge_sets": 0, "drawers": 0,
        },
        "L3": {
            "doors": 0, "shelves": 0, "backs": 1,
            "hinge_sets": 0, "drawers": 4, "drawer_box_panels": 16,
        },
        "L4": {
            "doors": 2, "shelves": 0, "backs": 0,
            "hinge_sets": 4, "drawers": 0,
        },
        "U1": {
            "doors": 1, "shelves": 0, "glass_shelves": 3,
            "backs": 1, "hinge_sets": 2, "glass_panels": 4,
            "profiles_108": 4, "glass_holders": 12, "drawers": 0,
        },
        "U2": {
            "doors": 1, "shelves": 0, "glass_shelves": 3,
            "backs": 1, "hinge_sets": 2, "glass_panels": 4,
            "profiles_108": 4, "glass_holders": 12, "drawers": 0,
        },
        "U3": {
            "doors": 3, "shelves": 1, "backs": 1,
            "hinge_sets": 6, "drawers": 0, "partitions": 1,
        },
        "T1": {
            "doors": 1, "shelves": 5, "backs": 1,
            "hinge_sets": 5, "drawers": 0,
        },
    }[module_id]
    dims_ok = (
        abs(dims["width"] - target["dimensions"]["width"]) < 0.5
        and abs(dims["height"] - target["dimensions"]["height"]) < 0.5
        and abs(dims["depth"] - target["dimensions"]["depth"]) < 0.5
    )
    features_ok = all(
        features.get(key) == value for key, value in expected.items()
    )
    holes_present = all(
        isinstance(panel.get("holes"), list)
        for panel in tree.get("panels") or []
        if panel.get("material") not in {
            "MODUS профиль-ручка KB93 врезной, без подсветки\rKB93",
            "Профиль 108 стеклодержатель\rPPG108G",
        }
    )
    total_holes = sum(
        len(panel.get("holes") or [])
        for panel in tree.get("panels") or []
        if isinstance(panel.get("holes"), list)
    )
    panels = tree.get("panels") or []
    total_cuts = sum(len(panel.get("cuts") or []) for panel in panels)
    groove_panels = [
        panel.get("name") for panel in panels
        if any(
            (cut.get("sign") or cut.get("name") or "").startswith("П4х8х16")
            for cut in (panel.get("cuts") or [])
        )
    ]
    has_back = int(features.get("backs") or 0) > 0
    rear_wall_grooves_ok = (
        (has_back and bool(groove_panels))
        or (not has_back and total_cuts == 0)
    )
    unassigned_non_glass = sum(
        int(panel.get("unassigned_holes") or 0)
        for panel in panels
        if "Gls/" not in str(panel.get("material") or "")
    )
    fasteners_total = sum(
        int(panel.get("connected_fasteners") or 0) for panel in panels
    )
    connections_ok = (
        fasteners_total > 0
        and total_holes > 0
        and unassigned_non_glass == 0
    )
    drilling_ok = (
        holes_present and total_holes > 0 and unassigned_non_glass == 0
    )
    butts = [
        butt
        for panel in panels
        for butt in (panel.get("butts") or [])
    ]
    edge_ok = bool(butts) and all(
        abs(float(butt.get("overhang") or 0)) < 1e-6
        and abs(float(butt.get("allowance") or 0)) < 1e-6
        for butt in butts
    )
    cnc_ok = all(
        panel.get("use_in_cnc") is True for panel in panels
        if panel.get("use_in_cnc") is not None
    )
    software_checks = [
        {
            "name": "dimensions",
            "ok": dims_ok,
            "detail": {"target": target["dimensions"], "actual": dims},
        },
        {
            "name": "required_elements",
            "ok": features_ok,
            "detail": {"expected": expected, "actual": features},
        },
        {
            "name": "b3d_reload_and_hash",
            "ok": b3d_path.is_file(),
            "detail": {"file": str(b3d_path), "sha256": b3d_sha},
        },
        {
            "name": "drilling_exported",
            "ok": drilling_ok,
            "detail": {
                "panels_with_holes": sum(
                    1 for panel in tree.get("panels") or []
                    if panel.get("holes")
                ),
                "total_holes": total_holes,
                "unassigned_holes_non_glass": unassigned_non_glass,
                "note": "Штатный путь БАЗИС 2022.12: "
                        "Panel.FindConnectedFasteners() → TFastener.Holes → "
                        "ToGlobal(); Panel.Holes в этой версии отсутствует.",
            },
        },
        {
            "name": "rear_wall_grooves",
            "ok": rear_wall_grooves_ok,
            "detail": {
                "backs": features.get("backs"),
                "total_cuts": total_cuts,
                "groove_panels": groove_panels,
                "note": "Пазы проверены через Panel.Cuts; у L4 задней "
                        "стенки нет, пазов быть не должно.",
            },
        },
        {
            "name": "edge_overhang",
            "ok": edge_ok,
            "detail": {
                "butt_count": len(butts),
                "overhang_values": sorted({
                    round(float(butt.get("overhang") or 0), 4)
                    for butt in butts
                }),
                "allowance_values": sorted({
                    round(float(butt.get("allowance") or 0), 4)
                    for butt in butts
                }),
                "note": "Panel.Butts[i].Overhung и Allowance; ширина/"
                        "толщина кромки в API B3D не заполнены (-1/0) и "
                        "берутся из кода кромки.",
            },
        },
        {
            "name": "connections",
            "ok": connections_ok,
            "detail": {
                "connected_fasteners": fasteners_total,
                "holes": total_holes,
                "unassigned_holes_non_glass": unassigned_non_glass,
                "note": "Все отверстия получены из соединений; "
                        "отверстия стекла не сверлятся.",
            },
        },
        {
            "name": "cnc_use",
            "ok": cnc_ok,
            "detail": {"panels_with_use_in_cnc_flag": sum(
                1 for panel in panels
                if panel.get("use_in_cnc") is True
            )},
        },
    ]
    blocking = _remarks(row)
    blocking.extend(
        {**item, "message": item.get("message", "")}
        for item in target.get("technology_blockers") or []
    )
    for check in software_checks:
        if not check["ok"] and check["name"] in {
            "dimensions", "required_elements", "b3d_reload_and_hash",
            "drilling_exported", "rear_wall_grooves", "edge_overhang",
            "connections", "cnc_use",
        }:
            blocking.append({
                "code": f"software_{check['name']}",
                "severity": "blocking",
                "message": f"Программная проверка не пройдена: {check['name']}",
                "detail": check.get("detail"),
            })
    if not drilling_ok:
        blocking.append({
            "code": "drilling_not_in_b3d",
            "severity": "blocking",
            "message": "В B3D нет отверстий панелей; фактическая сверловка "
                       "должна быть выполнена/принята технологом.",
        })
    tech_status = "pending" if blocking else "not_required"
    structural_failed = any(
        not check["ok"] for check in software_checks
        if check["name"] in {
            "dimensions", "required_elements", "b3d_reload_and_hash",
            "drilling_exported", "rear_wall_grooves", "edge_overhang",
            "connections", "cnc_use",
        }
    )
    status = (
        "software_check_failed"
        if structural_failed
        else "software_checked_with_blockers"
        if blocking
        else "software_checked"
    )
    record = {
        "id": f"REAL-KITCHEN-02:{module_id}",
        "real_module_id": module_id,
        "version": 4,
        "title": target["title"],
        "functional_type": target["type"],
        "dimensions_mm": target["dimensions"],
        "measured_mm": dims,
        "b3d_file": f"b3d/{module_id}_v6.b3d",
        "b3d_sha256": b3d_sha,
        "source_construction": target["source"],
        "source_deviations": target["deviations"],
        "elements": {
            "panels": [
                {
                    "name": p.get("name"),
                    "material": p.get("material"),
                    "width_mm": p.get("w"),
                    "height_mm": p.get("h"),
                    "thickness_mm": p.get("t"),
                    "holes": p.get("holes"),
                }
                for p in tree.get("panels") or []
            ],
            "features": features,
        },
        "procurement": row["procurement"],
        "purchase_spec": row["procurement"],
        "financial": row["financial"],
        "components": row["components"],
        "selections": row["selections"],
        "tier": row["tier"],
        "complete": row["complete"],
        "missing": row["missing"],
        "unverified_quantities": row["unverified_quantities"],
        "assumptions": row["assumptions"],
        "assignments": row["assignments"],
        "joint_nesting_scope": row["joint_nesting_scope"],
        "software_verification": {
            "status": "passed" if all(c["ok"] for c in software_checks) else "failed",
            "checks": software_checks,
        },
        "technology_acceptance": {
            "status": tech_status,
            "blocking_remarks": blocking,
            "note": "Программная проверка и фактическая приёмка разделены; "
                    "подпись технолога не подменяется автоматической проверкой.",
        },
        "blocking_remarks": blocking,
        "status": status,
        "approval_status": "pending",
        "approvals": {},
        "journal": [
            {
                "action": "construction_created",
                "actor": {"type": "automation", "id": "working-library-builder"},
                "at": at,
                "details": {
                    "source": target["source"]["name"],
                    "b3d_sha256": b3d_sha,
                    "pricing": "PriceMatch + bazis_procurement + order_calc",
                },
            },
            {
                "action": "software_verification",
                "actor": {"type": "automation", "id": "working-library-builder"},
                "at": at,
                "details": {
                    "status": "passed" if all(c["ok"] for c in software_checks) else "failed",
                    "checks": [c["name"] for c in software_checks],
                    "blocking_remarks": [r["code"] for r in blocking],
                },
            },
        ],
    }
    record["spec_sha256"] = hash_sha256(row["procurement"])
    record["version_hash"] = hash_sha256({
        "id": record["id"], "version": record["version"],
        "b3d_sha256": b3d_sha, "spec_sha256": record["spec_sha256"],
        "dimensions_mm": record["dimensions_mm"],
    })
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=DB_PATH)
    args = parser.parse_args()
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    catalog = load_project_catalog(args.database)
    policy = load_policy_from_sqlite(args.database)
    at = datetime.now(UTC).isoformat()
    library = load_library()
    module_ids = ("L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1")
    constructions = [
        item for item in library.get("constructions", [])
        if item.get("real_module_id") not in module_ids
    ]
    records = []
    alternative_catalog = library_catalog_with_alternatives(catalog)
    for module_id in module_ids:
        record = _record(
            module_id, raw["items"][module_id],
            catalog=catalog, policy=policy, at=at,
        )
        alternative_spec = library_tree_to_spec(
            raw["items"][module_id], module_id,
            project_name="REAL-KITCHEN-02",
        )
        alternative = evaluate_library_spec(
            alternative_spec,
            catalog=alternative_catalog,
            policy=policy,
            tier_key="base",
            matches=(
                library_price_matches("base")
                + library_alternative_matches()
            ),
            job_id=f"working-library-alt-{module_id}",
        )
        alternative_ids = {
            item["id"] for item in alternative_catalog.get("alternative", [])
        }
        alternative_lines = [
            line for line in alternative["procurement"].get("lines", [])
            if line.get("price_item_id") in alternative_ids
        ]
        record["alternative_materials"] = {
            "status": "alternative_reference_not_confirmed",
            "note": "Закрывает девять библиотечных источников по архивным "
                    "сметам и справочнику БАЗИС; не является подтверждённым "
                    "коммерческим прайсом и не входит в подтверждённый итог.",
            "materials": library_alternative_materials(),
            "purchase_known_rub": alternative["financial"]["purchase_known"],
            "final_cash": alternative["financial"]["final_cash"],
            "complete": alternative["complete"],
            "remaining_missing": alternative["missing"],
            "lines": alternative_lines,
            "delta_purchase_vs_confirmed_rub": round(
                alternative["financial"]["purchase_known"]
                - record["financial"]["purchase_known"],
                2,
            ),
        }
        records.append(record)
        constructions.append(record)
        (LIBRARY_DIR / f"{module_id}_v{record['version']}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    module_trees = {
        module_id: raw["items"][module_id] for module_id in module_ids
    }
    configurations = {}
    alternative_configurations = {}
    snapshot_info = {}
    for tier_key in ("base", "standard", "comfort"):
        config = combined_library_spec(
            module_trees, catalog, policy, tier_key=tier_key,
            job_id=f"working-library-order-all8-{tier_key}",
            project_name="REAL-KITCHEN-02",
        )
        configurations[tier_key] = config
        (LIBRARY_DIR / f"ORDER_{tier_key.upper()}_2026-12-15.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        alternative_config = combined_library_spec(
            module_trees,
            alternative_catalog,
            policy,
            tier_key=tier_key,
            matches=(
                library_price_matches(tier_key)
                + library_alternative_matches()
            ),
            job_id=f"working-library-order-all8-{tier_key}-alternative",
            project_name="REAL-KITCHEN-02",
        )
        alternative_config["alternative"] = {
            "status": "alternative_reference_not_confirmed",
            "note": "Девять библиотечных источников закрыты архивными "
                    "оценками/справочником БАЗИС; подтверждённым прайсом "
                    "не являются.",
        }
        alternative_configurations[tier_key] = alternative_config
        (LIBRARY_DIR / f"ORDER_{tier_key.upper()}_ALTERNATIVE_2026-12-15.json").write_text(
            json.dumps(alternative_config, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        stable_config = _stable_snapshot_config(config)
        snapshot_hash = hash_sha256(stable_config)
        snapshot_file = (
            LIBRARY_DIR
            / f"ORDER_{tier_key.upper()}_SNAPSHOT_{snapshot_hash[:12]}.json"
        )
        visual_file = (
            LIBRARY_DIR
            / f"ORDER_{tier_key.upper()}_VISUAL_{snapshot_hash[:12]}.svg"
        )
        if not visual_file.is_file():
            render_order_svg(
                module_trees,
                tier_key,
                config["name"],
                visual_file,
                purchase_known=config["financial"]["purchase_known"],
                final_cash=config["financial"]["final_cash"],
            )
        visual_sha = _sha(visual_file)
        snapshot = {
            "project": "REAL-KITCHEN-02",
            "tier": tier_key,
            "name": config["name"],
            "published_version": 4,
            "snapshot_hash": snapshot_hash,
            "immutable": True,
            "configuration": stable_config,
            "visualization": {
                "file": visual_file.name,
                "sha256": visual_sha,
            },
        }
        snapshot_payload = json.dumps(
            snapshot, ensure_ascii=False, indent=1, sort_keys=True,
            default=str,
        )
        if snapshot_file.is_file():
            existing = json.loads(snapshot_file.read_text(encoding="utf-8"))
            if existing.get("snapshot_hash") != snapshot_hash:
                raise RuntimeError(
                    f"снимок {snapshot_file.name} уже существует с другим хешем"
                )
        else:
            snapshot_file.write_text(snapshot_payload, encoding="utf-8")
        snapshot_info[tier_key] = {
            "tier": tier_key,
            "name": config["name"],
            "snapshot_hash": snapshot_hash,
            "snapshot_file": snapshot_file.name,
            "visualization_file": visual_file.name,
            "visualization_sha256": visual_sha,
        }
    combined = configurations["base"]
    (LIBRARY_DIR / "COMBINED_NESTING_2026-12-15.json").write_text(
        json.dumps(combined, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    (LIBRARY_DIR / "ORDER_CONFIGURATIONS_2026-12-15.json").write_text(
        json.dumps({
            "project": "REAL-KITCHEN-02",
            "note": "В трёх комплектациях меняются корпус, фасады, кромка и "
                    "петли. Подтверждённые цены и альтернативные материалы "
                    "разделены.",
            "configurations": [
                {
                    "tier": tier_key,
                    "name": config["name"],
                    "financial": config["financial"],
                    "complete": config["complete"],
                    "missing_count": len(config["missing"]),
                    "components": config["components"],
                    "nesting": [
                        {
                            "key": item["key"],
                            "sheets": item["sheets"],
                            "waste_percent": item.get("waste_percent"),
                        }
                        for item in config["procurement"].get("nesting") or []
                    ],
                    **snapshot_info[tier_key],
                }
                for tier_key, config in configurations.items()
            ],
            "alternative_configurations": [
                {
                    "tier": tier_key,
                    "name": config["name"],
                    "financial": config["financial"],
                    "complete": config["complete"],
                    "missing_count": len(config["missing"]),
                    "missing_sources": sorted({
                        item.get("source") for item in config["missing"]
                    }),
                }
                for tier_key, config in alternative_configurations.items()
            ],
        }, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    library = {
        "schema_version": 1,
        "published_version": 4,
        "alternative_materials": library_alternative_materials(),
        "updated_at": at,
        "constructions": constructions,
        "combined_order_nesting": {
            "file": "COMBINED_NESTING_2026-12-15.json",
            "tier": combined["tier"],
            "purchase_known": combined["financial"]["purchase_known"],
            "final_cash": combined["financial"]["final_cash"],
            "complete": combined["complete"],
            "missing": combined["missing"],
            "configurations": {
                tier_key: {
                    "name": config["name"],
                    "purchase_known": config["financial"]["purchase_known"],
                    "final_cash": config["financial"]["final_cash"],
                    "complete": config["complete"],
                    "missing_count": len(config["missing"]),
                }
                for tier_key, config in configurations.items()
            },
            "snapshots": snapshot_info,
            "alternative_configurations": {
                tier_key: {
                    "name": config["name"],
                    "purchase_known": config["financial"]["purchase_known"],
                    "final_cash": config["financial"]["final_cash"],
                    "complete": config["complete"],
                    "missing_count": len(config["missing"]),
                }
                for tier_key, config in alternative_configurations.items()
            },
        "note": "Заказ из 8 модулей рассчитан через PriceMatch, "
                    "bazis_procurement и calculate_order.",
        },
    }
    library["propagation"] = {
        "status": "all_modules_prepared",
        "note": "Восемь модулей собраны и пересчитаны через коммерческий "
                "прайс; блокирующие замечания не скрыты.",
    }
    index_path = LIBRARY_DIR / "ORDER_SNAPSHOT_INDEX_2026-12-15.json"
    if index_path.is_file():
        index = json.loads(index_path.read_text(encoding="utf-8"))
    else:
        index = {"project": "REAL-KITCHEN-02", "snapshots": []}
    known_hashes = {
        item.get("snapshot_hash") for item in index.get("snapshots", [])
    }
    for info in snapshot_info.values():
        if info["snapshot_hash"] not in known_hashes:
            index["snapshots"].append(info)
            known_hashes.add(info["snapshot_hash"])
    index_path.write_text(
        json.dumps(index, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    save_library(library)
    append_journal(
        library,
        action="working_library_published",
        actor={"type": "automation", "id": "working-library-builder"},
        details={
            "modules": list(module_ids), "at": at,
            "pricing": "commercial_price_book",
        },
    )
    save_library(library)
    summary = {
        record["real_module_id"]: {
            "status": record["status"],
            "version": record["version"],
            "b3d": record["b3d_file"],
            "b3d_sha256": record["b3d_sha256"],
            "purchase_known": record["financial"]["purchase_known"],
            "final_cash": record["financial"]["final_cash"],
            "complete": record["complete"],
            "missing": len(record["missing"]),
            "blocking": len(record["blocking_remarks"]),
            "checks": {
                item["name"]: item["ok"]
                for item in record["software_verification"]["checks"]
            },
        }
        for record in records
    }
    summary["order_all8"] = {
        "purchase_known": combined["financial"]["purchase_known"],
        "final_cash": combined["financial"]["final_cash"],
        "configurations": {
            tier_key: {
                "name": config["name"],
                "purchase_known": config["financial"]["purchase_known"],
                "final_cash": config["financial"]["final_cash"],
                "complete": config["complete"],
                "missing": len(config["missing"]),
            }
            for tier_key, config in configurations.items()
        },
        "alternative_configurations": {
            tier_key: {
                "name": config["name"],
                "purchase_known": config["financial"]["purchase_known"],
                "final_cash": config["financial"]["final_cash"],
                "complete": config["complete"],
                "missing": len(config["missing"]),
            }
            for tier_key, config in alternative_configurations.items()
        },
        "nesting": [
            {
                "key": item["key"], "sheets": item["sheets"],
                "waste_percent": item.get("waste_percent"),
            }
            for item in combined["procurement"].get("nesting") or []
        ],
        "missing": len(combined["missing"]),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
