"""Собрать рабочую библиотеку L1/U1 через действующий прайс и финядро."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    append_journal,
    combined_library_spec,
    evaluate_library_spec,
    hash_sha256,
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
            "снята столешница, корпус Lamarty 16, двери F/19 19 мм",
        },
        "deviations": [
            ("Библиотечная конструкция имеет две верхние планки и цоколь; "
            "в PRO100 L1 — сплошная крыша без цоколя. Цоколь оставлен "
            "частью библиотечной базы, столешница удалена как контекст."),
            ("Задняя стенка библиотеки ЛДВП 4 мм; в PRO100 — ХДФ 3 мм. "
            "Разница 1 мм зафиксирована, соединение/паз не менялись."),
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
            ("Задняя стенка ЛДВП 4 мм вместо ХДФ 3 мм; правая пара "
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
            "библиотечной базе; сверловка в B3D не выгружена."),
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
            ("Третья створка добавлена панелью из библиотечного фрагмента; "
            "в корпусе осталась библиотечная пара петель (4 чашки) — "
            "для трёх створок требуется подтверждение/добавление петель "
            "и монтажных планок."),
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
            "operation": "снята столешница; библиотечные 4 ящика и фасады "
            "сохранены без растягивания заводских коробов",
        },
        "deviations": [
            ("Глубина корпуса библиотеки 550 мм при цели 560 мм: заводские "
            "ящичные короба не растягивались; нужна технологическая "
            "вставка/пересборка задней стенки."),
            ("Библиотечные короба KB/120 — factory-аналог; в PRO100 "
            "первично 4 короба Tandem 526 мм. Количество 4 подтверждено."),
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
    spec = library_tree_to_spec(tree, module_id)
    row = evaluate_library_spec(
        spec, catalog=catalog, policy=policy, tier_key="base",
        matches=library_price_matches(), job_id=f"working-library-{module_id}",
    )
    b3d_path = B3D_DIR / f"{module_id}_v1.b3d"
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
            "hinge_sets": 0, "drawers": 4,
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
            "hinge_sets": 6, "drawers": 0,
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
    drilling_ok = holes_present and total_holes > 0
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
                "note": "B3D API Holes проверен; у библиотечных панелей "
                        "отверстий нет — сверловка не выгружена/не выполнена",
            },
        },
    ]
    blocking = _remarks(row)
    for check in software_checks:
        if not check["ok"] and check["name"] in {
            "dimensions", "required_elements", "b3d_reload_and_hash",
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
        "version": 1,
        "title": target["title"],
        "functional_type": target["type"],
        "dimensions_mm": target["dimensions"],
        "measured_mm": dims,
        "b3d_file": f"b3d/{module_id}_v1.b3d",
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
    for module_id in module_ids:
        record = _record(
            module_id, raw["items"][module_id],
            catalog=catalog, policy=policy, at=at,
        )
        records.append(record)
        constructions.append(record)
        (LIBRARY_DIR / f"{module_id}_v1.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    module_trees = {
        module_id: raw["items"][module_id] for module_id in module_ids
    }
    configurations = {}
    for tier_key in ("base", "standard", "comfort"):
        config = combined_library_spec(
            module_trees, catalog, policy, tier_key=tier_key,
            job_id=f"working-library-order-all8-{tier_key}",
        )
        configurations[tier_key] = config
        (LIBRARY_DIR / f"ORDER_{tier_key.upper()}_2026-12-15.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
    combined = configurations["base"]
    (LIBRARY_DIR / "COMBINED_NESTING_2026-12-15.json").write_text(
        json.dumps(combined, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    (LIBRARY_DIR / "ORDER_CONFIGURATIONS_2026-12-15.json").write_text(
        json.dumps({
            "project": "REAL-KITCHEN-02",
            "note": "В трех комплектациях зафиксированы принятые материалы/"
                    "фасады/кромка; по правилам вариантов меняются петли.",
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
                }
                for tier_key, config in configurations.items()
            ],
        }, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    library = {
        "schema_version": 1,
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
        "note": "Заказ из 8 модулей рассчитан через PriceMatch, "
                    "bazis_procurement и calculate_order.",
        },
    }
    library["propagation"] = {
        "status": "all_modules_prepared",
        "note": "Восемь модулей собраны и пересчитаны через коммерческий "
                "прайс; блокирующие замечания не скрыты.",
    }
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
