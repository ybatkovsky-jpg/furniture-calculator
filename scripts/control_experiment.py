"""Контрольный эксперимент: количество × цена, четыре комбинации.

Для каждого сопоставимого проекта:

1. количество менеджера × исторические цены менеджера (эталон);
2. количество менеджера × текущий прайс;
3. количество программы × исторические цены менеджера;
4. количество программы × текущий прайс.

Сравниваются только компоненты, у которых есть обе стороны: ЛДСП, кромка,
ХДФ, петли. Это позволяет отделить ошибку количества от разницы прайсов.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\control_experiment.py
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from reconstruction_cost import (
    HDF_SHEET_M2,
    _pick_price,
    _pick_sheet_price,
    load_price_catalog,
)

logger = logging.getLogger("control_experiment")

DEFAULT_MAP = Path("temp") / "dataset_map.json"
DEFAULT_RECONCILE = Path("temp") / "reconcile_quantities.json"
DEFAULT_PROJECTS = Path("temp") / "pro100_projects.json"
DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_DB = _PROJECT_ROOT / "data" / "furniture.db"
DEFAULT_OUT = Path("docs") / "control_experiment_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "control_experiment.json"

METRICS = ("ldsp", "edge", "hdf", "hinges")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _manager(sheet: dict[str, Any]) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for line in sheet["items"]:
        if line.get("amount_inferred") or float(line["quantity"] or 0) <= 0:
            continue
        metric = line["metric"]
        if metric not in METRICS:
            continue
        bucket = result.setdefault(metric, {"qty": 0.0, "amount": 0.0})
        bucket["qty"] += float(line["quantity"])
        bucket["amount"] += float(line["amount"])
    return result


def _our_qty(case: dict[str, Any], project: dict[str, Any]) -> dict[str, float | None]:
    ldsp = sum(row["sheets"] for row in case["brand_sheets"]["rows"])
    hdf_area = float(project.get("by_kind", {}).get("hdf", {}).get("area_m2") or 0)
    return {
        "ldsp": float(ldsp),
        "edge": float(case["geometry"]["perimeter16_m"]),
        "hdf": float(math.ceil(hdf_area / HDF_SHEET_M2)) if hdf_area else None,
        "hinges": float(project.get("hinges_model") or 0),
    }


def _our_price(
    metric: str, case: dict[str, Any], items: list[dict[str, Any]]
) -> float | None:
    if metric == "ldsp":
        # Средневзвешенная цена по брендам проекта.
        total_area = 0.0
        total_cost = 0.0
        for row in case["brand_sheets"]["rows"]:
            price = _pick_sheet_price(items, row["brand"])
            if price is None:
                continue
            total_area += row["area16_m2"]
            total_cost += row["area16_m2"] * price
        return total_cost / total_area if total_area else None
    if metric == "edge":
        return _pick_price(items, ("Кромка",))
    if metric == "hdf":
        return _pick_price(items, ("ХДФ",))
    if metric == "hinges":
        return _pick_price(items, ("Петли",))
    return None


def build() -> tuple[list[dict[str, Any]], int]:
    rows = _load(DEFAULT_MAP)
    cases = {
        (case["book"], case["sheet"]): case
        for case in _load(DEFAULT_RECONCILE)
    }
    projects = {project["folder"]: project for project in _load(DEFAULT_PROJECTS)}
    books = _load(DEFAULT_BOOKS)
    items = load_price_catalog(DEFAULT_DB)
    sheets = {
        (book["name"], sheet["sheet"]): sheet
        for book in books
        for sheet in book["sheets"]
    }

    result = []
    skipped = 0
    for row in rows:
        if row.get("confidence") not in ("verified", "high", "medium"):
            skipped += 1
            continue
        matched = row.get("matched") or {}
        key = (matched.get("book"), matched.get("sheet"))
        sheet = sheets.get(key)
        case = cases.get(key)
        project = projects.get(row["project"])
        if not sheet or not case or not project or case.get("duplicate"):
            continue
        manager = _manager(sheet)
        our_qty = _our_qty(case, project)
        calc1 = calc2 = calc3 = calc4 = 0.0
        used = []
        for metric in METRICS:
            mgr = manager.get(metric)
            if not mgr or mgr["qty"] <= 0 or mgr["amount"] <= 0:
                continue
            our_price = _our_price(metric, case, items)
            our_quantity = our_qty.get(metric)
            if our_price is None or our_quantity is None:
                continue
            manager_price = mgr["amount"] / mgr["qty"]
            calc1 += mgr["qty"] * manager_price
            calc2 += mgr["qty"] * our_price
            calc3 += our_quantity * manager_price
            calc4 += our_quantity * our_price
            used.append(metric)
        if calc1 <= 0:
            continue
        result.append(
            {
                "project": row["project"],
                "confidence": row["confidence"],
                "book": matched.get("book"),
                "sheet": matched.get("sheet"),
                "metrics": used,
                "calc1_manager_prices": round(calc1, 2),
                "calc2_manager_qty_our_prices": round(calc2, 2),
                "calc3_our_qty_manager_prices": round(calc3, 2),
                "calc4_our_qty_our_prices": round(calc4, 2),
                "price_effect": round(calc2 / calc1 - 1, 4),
                "quantity_effect": round(calc3 / calc1 - 1, 4),
                "combined_effect": round(calc4 / calc1 - 1, 4),
            }
        )
    return result, skipped


def summarize(rows: list[dict[str, Any]], skipped: int = 0) -> dict[str, Any]:
    def agg(key: str) -> dict[str, float]:
        values = [abs(row[key]) for row in rows]
        signed = [row[key] for row in rows]
        if not values:
            return {"count": 0}
        ordered = sorted(values)
        return {
            "count": len(values),
            "mean_abs": round(statistics.fmean(values), 4),
            "median_abs": round(statistics.median(values), 4),
            "max_abs": round(ordered[-1], 4),
            "mean_signed": round(statistics.fmean(signed), 4),
        }

    return {
        "cases": len(rows),
        "skipped_low_confidence": skipped,
        "price_effect": agg("price_effect"),
        "quantity_effect": agg("quantity_effect"),
        "combined_effect": agg("combined_effect"),
    }


def render(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = [
        "# Контрольный эксперимент: количество × цена — 2026-12-12",
        "",
        ("Компоненты: ЛДСП, кромка, ХДФ, петли. Эталон — количество и цены "
        "книги менеджера. Ошибки считаются к эталону."),
        "",
        ("| Проект | Метрики | 1: мен.кол×мен.цена | 2: мен.кол×наш прайс | "
        "3: наше кол×мен.цена | 4: наше кол×наш прайс | Цена | Кол-во | Итог |"),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['project'][:28]} | {','.join(row['metrics'])} | "
            f"{row['calc1_manager_prices']:.0f} | "
            f"{row['calc2_manager_qty_our_prices']:.0f} | "
            f"{row['calc3_our_qty_manager_prices']:.0f} | "
            f"{row['calc4_our_qty_our_prices']:.0f} | "
            f"{row['price_effect']:+.1%} | {row['quantity_effect']:+.1%} | "
            f"{row['combined_effect']:+.1%} |"
        )
    lines += [
        "",
        "Сводка:",
        "",
        "| Эффект | Кейсов | Среднее | Медиана | Максимум |",
        "|---|---|---|---|---|",
    ]
    for key, label in (
        ("price_effect", "разница прайсов"),
        ("quantity_effect", "ошибка количества"),
        ("combined_effect", "итого"),
    ):
        stat = summary[key]
        lines.append(
            f"| {label} | {stat.get('count', 0)} | {stat.get('mean_abs', '—')} | "
            f"{stat.get('median_abs', '—')} | {stat.get('max_abs', '—')} |"
        )
    lines += [
        "",
        ("Это только сопоставимые компоненты. Фасады, стекло, столешница и "
        "подсветка в эксперимент не входят, потому что для них нет нашей "
        "количественной реконструкции из деталировки."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Контрольный эксперимент 2×2")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows, skipped = build()
    summary = summarize(rows, skipped)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(rows, summary), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Кейсов: %s; сводка: %s", len(rows), json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
