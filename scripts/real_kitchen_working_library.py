"""Собрать рабочую библиотеку L1/U1 из фактических B3D, спецификации и раскроя."""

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

from app.services.bazis_working_library import (
    LIBRARY_DIR,
    append_journal,
    build_combined_nesting,
    build_purchase_spec,
    canonical_json,
    load_library,
    load_price_catalog,
    save_library,
)
from app.services.pricing_policy import load_policy_from_sqlite

RAW = ROOT / "docs" / "bazis" / "working_library" / "raw" / "final_L1_U1.json"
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
            "снята столешница, плита/корпус Lamarty 16, двери F/19 19 мм",
        },
        "deviations": [
            ("Библиотечная конструкция имеет две верхние планки и цоколь; "
            "в PRO100 L1 — сплошная крыша без цоколя. Цоколь оставлен "
            "частью библиотечной базы, столешница удалена как контекст."),
            ("Задняя стенка библиотеки ЛДВП 4 мм; в PRO100 — ХДФ 3 мм. "
            "Разница 1 мм зафиксирована, соединение/паз не менялись."),
            ("Фурнитура библиотеки: петля PS0, ручка-скоба 96 (RS/96), "
            "ножки NPH100/NPH100K. Для закупки ручка заменена на "
            "BH.04.096.PC; петли PS0 — библиотечный аналог, не FIRMAX."),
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
            "18 мм с профилем 108 и 3 стеклянные полки 5 мм с "
            "полкодержателями PG-D5x9; правая фурнитура удалена",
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
        "shelves": solid_shelves,
        "glass_shelves": glass_shelves,
        "glass_panels": glass,
        "profiles_108": profiles,
        "backs": backs,
        "hinge_sets": leaf_names.count("Петля накладная, чашка петли"),
        "glass_holders": leaf_names.count("Полкодержатель стекло PG-D5x9"),
    }


def _record(
    module_id: str,
    tree: dict,
    *,
    catalog: dict,
    policy,
    at: str,
) -> dict:
    spec = build_purchase_spec(
        tree, module_id, catalog=catalog, policy=policy,
        job_id=f"working-library-{module_id}",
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
            "backs": 1, "hinge_sets": 4,
        },
        "U1": {
            "doors": 1, "shelves": 0, "glass_shelves": 3,
            "backs": 1, "hinge_sets": 2, "glass_panels": 4,
            "profiles_108": 4, "glass_holders": 12,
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
    nesting_ok = all(
        item.get("sheets", 0) > 0
        and all(
            layout.get("parts") for layout in item.get("layouts") or []
        )
        for item in spec.get("nesting", {}).values()
    )
    checks = [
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
            "name": "purchase_spec_complete",
            "ok": bool(spec.get("complete") and not spec.get("unmapped_hardware")),
            "detail": {
                "lines": len(spec.get("lines") or []),
                "unmapped_hardware": spec.get("unmapped_hardware"),
            },
        },
        {
            "name": "joint_nesting",
            "ok": nesting_ok,
            "detail": {
                item: {
                    "sheets": value.get("sheets"),
                    "waste_percent": value.get("waste_percent"),
                }
                for item, value in (spec.get("nesting") or {}).items()
            },
        },
        {
            "name": "cost_reproducible",
            "ok": (
                "financial" in spec
                and abs(
                    spec["purchase_total_rub"]
                    - sum(float(line["amount_rub"]) for line in spec["lines"])
                ) < 0.01
            ),
            "detail": {
                "purchase_total": spec.get("purchase_total_rub"),
                "final_cash": (
                    spec.get("financial") or {}
                ).get("final_cash"),
            },
        },
    ]
    status = (
        "technologically_verified"
        if all(item["ok"] for item in checks)
        else "verification_failed"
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
                }
                for p in tree.get("panels") or []
            ],
            "features": features,
        },
        "purchase_spec": spec,
        "financial": spec.get("financial"),
        "verification": {
            "status": "passed" if status == "technologically_verified" else "failed",
            "checks": checks,
        },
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
                    "source_deviations": target["deviations"],
                },
            },
            {
                "action": "verification",
                "actor": {"type": "automation", "id": "working-library-builder"},
                "at": at,
                "details": {
                    "status": status,
                    "checks": [item["name"] for item in checks],
                },
            },
        ],
    }
    record["version_hash"] = hashlib.sha256(
        canonical_json({
            "id": record["id"],
            "version": record["version"],
            "b3d_sha256": b3d_sha,
            "purchase_spec": spec,
        }).encode("utf-8")
    ).hexdigest()
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=DB_PATH)
    args = parser.parse_args()
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    catalog = load_price_catalog()
    policy = load_policy_from_sqlite(args.database)
    at = datetime.now(UTC).isoformat()
    library = load_library()
    constructions = [
        item for item in library.get("constructions", [])
        if item.get("real_module_id") not in {"L1", "U1"}
    ]
    records = []
    for module_id, key in (("L1", "l1"), ("U1", "u1")):
        record = _record(
            module_id, raw["items"][key],
            catalog=catalog, policy=policy, at=at,
        )
        records.append(record)
        constructions.append(record)
        (LIBRARY_DIR / f"{module_id}_v1.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    library = {
        "schema_version": 1,
        "updated_at": at,
        "constructions": constructions,
    }
    combined = build_combined_nesting(
        [raw["items"]["l1"], raw["items"]["u1"]], catalog=catalog,
    )
    (LIBRARY_DIR / "COMBINED_NESTING_2026-12-15.json").write_text(
        json.dumps(combined, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    library["combined_order_nesting"] = {
        "file": "COMBINED_NESTING_2026-12-15.json",
        "sheets_total": combined["sheets_total"],
        "purchase_total_rub": combined["purchase_total_rub"],
        "note": combined["note"],
    }
    library["propagation"] = {
        "status": "prepared_not_falsely_accepted",
        "note": (
            "L1/U1 проверены; остальные шесть не повышаются без подходящей "
            "библиотечной конструкции и повторной проверки."
        ),
        "modules": {
            "U2": "тот же витринный рецепт; нужна сборка базы 900×720×350",
            "U3": "нет базы 1100×720 с 3 дверями; не растягивать",
            "L2": "нет 800-базы с нишей духовки; не растягивать",
            "L3": "первично 4 ящика; библиотечная база глубиной 550 и "
                  "factory-короба, нужна Tandem/панельная версия",
            "L4": "нет готовой 1000-мойки с полкой/стенкой; не растягивать",
            "T1": "нет 700×2470 пенала под холодильник с одной дверью",
        },
    }
    save_library(library)
    append_journal(
        library,
        action="working_library_published",
        actor={"type": "automation", "id": "working-library-builder"},
        details={"modules": ["L1", "U1"], "at": at},
    )
    save_library(library)
    summary = {
        record["real_module_id"]: {
            "status": record["status"],
            "version": record["version"],
            "b3d": record["b3d_file"],
            "b3d_sha256": record["b3d_sha256"],
            "purchase_total": record["purchase_spec"]["purchase_total_rub"],
            "final_cash": (record.get("financial") or {}).get("final_cash"),
            "checks": {
                item["name"]: item["ok"]
                for item in record["verification"]["checks"]
            },
        }
        for record in records
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
