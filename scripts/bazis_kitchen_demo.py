"""Сквозной расчёт тестовой кухни из проверенных модулей БАЗИС.

1. Собирает кухню из пяти проверенных 650-модулей (base, drawer, upper, tall,
   corner) через шлюз БАЗИС (`build_tree`), либо читает сохранённое дерево.
2. Дерево → `tree_to_spec` (фактическая деталировка: панели, кромки).
3. Комплекты фурнитуры считаются по структурным узлам (чашка петли = одна
   петля, тело ручки = одна ручка); остальная фурнитура остаётся без
   подтверждённого количества и цены.
4. Три комплектации (base/standard/comfort) считаются существующим ядром:
   `build_procurement` → `Estimate` → `cost_calc.calculate_cost`.

Новый калькулятор не создаётся: количества и цены приходят из уже
существующих модулей.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

ROOT = Path(r"C:\Users\Public\BazisAcceptanceGateway")
WORK = Path(__file__).resolve().parents[1]
if str(WORK) not in sys.path:
    sys.path.insert(0, str(WORK))
OUT = WORK / "temp" / "kitchen"
MODULE_BATCH = Path(
    r"D:\БИЗНЕС\ПРО МЕБЕЛЬ\furniture-calculator\temp\stage2\batch_width_plus.json"
)

MODULE_FILES = {
    "base": "stage2_width_plus_base.b3d",
    "drawer": "stage2_width_plus_drawer.b3d",
    "upper": "stage2_width_plus_upper.b3d",
    "tall": "stage2_width_plus_tall.b3d",
    "corner": "stage2_width_plus_corner.b3d",
}
from app.services.bazis_kitchen_layout import MODULES as KITCHEN_MODULES

PLACEMENT = {
    module.key: (module.target_x_mm, module.target_y_mm, module.z_mm)
    for module in KITCHEN_MODULES
}


def _short(name: object) -> str:
    return re.split(r"[\r\n]", str(name or ""))[0].strip()


def submit(payload: dict, timeout: int = 300) -> dict:
    job_id = uuid.uuid4().hex
    job = dict(payload, job_id=job_id)
    (ROOT / "inbox" / f"{job_id}.json").write_text(
        json.dumps(job, ensure_ascii=False), encoding="utf-8"
    )
    result_path = ROOT / "outbox" / f"{job_id}.json"
    started = time.time()
    while time.time() - started < timeout:
        if result_path.exists():
            time.sleep(0.5)
            return json.loads(result_path.read_text(encoding="utf-8"))
        time.sleep(2)
    raise TimeoutError(f"job {job_id} not finished")


def build_kitchen() -> dict:
    modules = []
    for name, filename in MODULE_FILES.items():
        path = ROOT / "output" / filename
        if not path.exists():
            raise FileNotFoundError(path)
        x, y, z = PLACEMENT[name]
        modules.append({"path": str(path), "x": x, "y": y, "z": z})
    save = ROOT / "output" / "stage4_test_kitchen.b3d"
    if save.exists():
        save.unlink()
    result = submit(
        {"operation": "build_tree", "modules": modules, "save_to": str(save), "timeout_sec": 400},
        timeout=450,
    )
    if result.get("status") != "success":
        raise RuntimeError(result.get("error") or "build_tree failed")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tree.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def hardware_counts(objects: list[dict]) -> tuple[dict[str, int], Counter]:
    """Полные комплекты: чашка = петля, тело ручки = ручка; остальное не считаем."""
    leaves = [
        o
        for o in objects
        if not o.get("count") and (o.get("thickness") or 0) <= 0 and o.get("bounds_mm")
    ]
    names = [_short(o.get("name")).casefold() for o in leaves]
    cups = sum(1 for n in names if n.endswith("чашка петли"))
    handles = sum(1 for n in names if n == "ручка-скоба 96мм")
    return {"hinges": cups, "handles": handles}, Counter(names)


def hardware_from_modules() -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """Сумма комплектов по проверенным модулям (без дублей сборки)."""
    data = json.loads(MODULE_BATCH.read_text(encoding="utf-8"))
    totals = {"hinges": 0, "handles": 0}
    detail: dict[str, dict[str, int]] = {}
    for rec in data.get("batch") or []:
        if rec.get("status") != "success":
            continue
        counts, _ = hardware_counts(rec.get("objects") or [])
        detail[str(rec.get("id"))] = counts
        for key in totals:
            totals[key] += counts[key]
    return totals, detail


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", default="")
    parser.add_argument("--database", type=Path, required=True,
                        help="Изолированная копия прайса для диагностики")
    parser.add_argument("--profit-rate", type=float, default=None,
                        help="Явный альтернативный сценарий, не утверждённая политика")
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("--database: файл копии прайса не найден")
    if args.tree:
        tree = json.loads(Path(args.tree).read_text(encoding="utf-8"))
    else:
        tree = build_kitchen()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tree.json").write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")

    from app.services.bazis_tier_estimate import tier_estimate
    from app.services.bazis_tree_import import tree_to_spec

    spec = tree_to_spec(tree)
    if MODULE_BATCH.exists():
        hw, detail = hardware_from_modules()
    else:
        hw, _ = hardware_counts(tree.get("objects") or [])
        detail = {}
    (OUT / "hardware.json").write_text(
        json.dumps({"counts": hw, "by_module": detail}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )

    db_path = args.database.resolve()
    rows = []
    for tier in ("base", "standard", "comfort"):
        row = tier_estimate(
            spec,
            tier_key=tier,
            db_path=db_path,
            hardware_counts=hw,
            job_id="stage4-test-kitchen",
            # Без явного сценария коэффициенты берутся из текущей конфигурации.
            # Несовпадение с реестром политики помечается в диагностике.
            profit_rate=args.profit_rate,
        )
        rows.append(row)
        print(
            f"{row['name']}: purchase={row['financial']['purchase_known']:.2f} "
            f"confirmed={row['financial']['purchase_confirmed']:.2f} "
            f"assumed={row['financial']['purchase_assumed']:.2f} "
            f"manufacturing={row['financial']['manufacturing']:.2f} "
            f"installation={row['financial']['installation']:.2f} "
            f"profit={row['financial']['profit']:.2f} "
            f"diagnostic_total={row['financial']['final_cash']:.2f} "
            f"client_price={row['client_price']['status']} "
            f"missing={len(row['missing'])} complete={row['complete']}"
        )

    payload = [
        {
            "tier": row["tier"],
            "name": row["name"],
            "selections": row["selections"],
            "financial": row["financial"],
            "components": row["components"],
            "components_confirmed": row["components_confirmed"],
            "components_assumed": row["components_assumed"],
            "components_unverified_quantity": row["components_unverified_quantity"],
            "policy": row["policy"],
            "diagnostic_only": True,
            "lines_total": row["lines_total"],
            "lines_match_subtotal": row["lines_match_subtotal"],
            "missing": row["missing"],
            "unverified_quantities": row.get("unverified_quantities") or [],
            "assumptions": row.get("assumptions") or [],
            "assignments": row.get("assignments") or [],
            "joint_nesting_scope": row.get("joint_nesting_scope"),
            "complete": row["complete"],
            "client_price": row["client_price"],
            "blocking": row["blocking"],
            "geometry_notes": row["geometry_notes"],
            "lines": (row["procurement"].get("lines") or []),
            "sheet_nesting": [
                line
                for line in row["procurement"].get("lines") or []
                if line.get("quantity_basis") == "geometric_sheet_nesting"
            ],
            "estimate_issues": [issue.as_dict() for issue in row["estimate"].issues],
            "can_approve": row["estimate"].can_approve,
        }
        for row in rows
    ]
    (OUT / "tiers.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "spec.json").write_text(
        json.dumps(spec.as_dict(), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    summary = {
        "tree_objects": len(tree.get("objects") or []),
        "hardware": hw,
        "spec_warnings": len(spec.warnings),
        "tiers": [
            {k: row[k] for k in ("tier", "name", "financial", "lines_total", "complete", "blocking")}
            for row in payload
        ],
    }
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("hardware:", hw, "spec warnings:", len(spec.warnings))


if __name__ == "__main__":
    main()
