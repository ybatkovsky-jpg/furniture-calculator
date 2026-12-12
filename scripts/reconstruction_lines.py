"""Построчный разбор ошибки стоимости из деталировки (89 %).

Для принятых кейсов сравнивает компоненты: ЛДСП, кромка, ХДФ, петли, ящики.
Показывает абсолютное отклонение в рублях и причину, отсортированное по
вкладу. Это не новая калибровка, а локализация ошибки.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\reconstruction_lines.py
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("reconstruction_lines")

DEFAULT_IN = Path("temp") / "reconstruction_cost.json"
DEFAULT_OUT = Path("docs") / "reconstruction_lines_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "reconstruction_lines.json"


def _reason(metric: str, manager_qty: float, our_qty: float, manager_amount: float, our_amount: float) -> str:
    if manager_amount > 0 and our_amount == 0:
        return "компонент не смоделирован"
    if metric == "hdf" and manager_qty > our_qty:
        return "ХДФ не учтён в деталировке"
    if metric == "edge" and manager_qty > our_qty * 1.5:
        return "кромка только по 16-мм ЛДСП, без ХДФ/фасадов"
    if metric == "hinges" and manager_qty > our_qty:
        return "петли недосчитаны"
    if metric == "drawers" and manager_qty > our_qty:
        return "ящичные системы не смоделированы"
    if metric == "ldsp" and manager_amount > our_amount * 1.3:
        return "другой бренд/цена ЛДСП"
    return "расхождение количества/цены"


def build(case: dict[str, Any]) -> dict[str, Any]:
    estimate = case["estimate"]["components"]
    manager = case["manager"]
    mapping = {
        "ldsp": ("ldsp_cost", "ldsp_sheets"),
        "edge": ("edge_cost", "edge_m"),
        "hdf": ("hdf_cost", "hdf_sheets"),
        "hinges": ("hinge_cost", "hinges"),
        "drawers": ("drawer_cost", "drawer_systems"),
    }
    rows = []
    for metric, (cost_key, qty_key) in mapping.items():
        manager_amount = float(manager.get("by_metric", {}).get(metric) or 0)
        our_amount = float(estimate.get(cost_key) or 0)
        manager_qty = float(manager.get("quantities", {}).get(metric) or 0)
        our_qty = float(estimate.get(qty_key) or 0)
        delta = manager_amount - our_amount
        rows.append(
            {
                "metric": metric,
                "manager_amount": round(manager_amount, 2),
                "our_amount": round(our_amount, 2),
                "delta_rub": round(delta, 2),
                "manager_qty": manager_qty,
                "our_qty": our_qty,
                "reason": _reason(metric, manager_qty, our_qty, manager_amount, our_amount),
            }
        )
    rows.sort(key=lambda row: -abs(row["delta_rub"]))
    manager_total = sum(row["manager_amount"] for row in rows)
    our_total = sum(row["our_amount"] for row in rows)
    return {
        "project": case["project"],
        "sheet": case.get("sheet"),
        "manager_total": round(manager_total, 2),
        "our_total": round(our_total, 2),
        "error": case.get("error"),
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Построчный разбор ошибки")
    parser.add_argument("--in", dest="input", default=str(DEFAULT_IN))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    data = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
    seen = set()
    cases = []
    for case in data.get("accepted", []):
        project_key = re.sub(r"\s*\(\d+\)\s*$", "", case["project"]).strip()
        if project_key in seen:
            continue
        if float(case.get("manager", {}).get("cost") or 0) <= 0:
            continue
        seen.add(project_key)
        cases.append(build(case))
    payload = {"cases": cases}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Построчный разбор ошибки стоимости — 2026-12-12",
        "",
        "Принятые кейсы, уникальные проекты. Отклонение = менеджер − расчёт.",
        "",
    ]
    for case in cases:
        lines += [
            f"## {case['project']} / {case['sheet']}",
            "",
            (f"Ошибка: **{case['error']:.1%}**; менеджер {case['manager_total']:.2f} ₽, "
            f"расчёт {case['our_total']:.2f} ₽."),
            "",
            "| Компонент | Кол-во мен. | Кол-во расч. | Сумма мен. | Сумма расч. | Δ, ₽ | Причина |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in case["rows"]:
            lines.append(
                f"| {row['metric']} | {row['manager_qty']} | {row['our_qty']} | "
                f"{row['manager_amount']:.2f} | {row['our_amount']:.2f} | "
                f"{row['delta_rub']:+.2f} | {row['reason']} |"
            )
        lines.append("")
    lines += [
        ("Вывод: основной вклад — не цена, а отсутствующие компоненты (ХДФ, "
        "кромка по всем торцам, ящики) и недосчёт петель. Такой кейс нельзя "
        "считать принятым: неполный состав должен блокировать КП."),
        "",
    ]
    out.write_text("\n".join(lines), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Кейсов: %s", len(cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
