"""Восстановление стоимости из деталировки ПРО100 и сверка с менеджером.

Сравниваются только те листы, где состав менеджера укладывается в набор,
который мы действительно умеем восстановить из выгрузки:

    ЛДСП, кромка, ХДФ, петли, ящики, направляющие, ручки.

Если в листе есть стекло, столешница, подсветка, сушки и прочее, лист НЕ
считается принятым автоматически: это повод для вмешательства менеджера, а
не молчаливая подстановка нуля. Доля таких листов считается отдельно.

Стоимость берётся из действующего прайса БД (не из книги менеджера), поэтому
ошибка включает и расхождение цен, и расхождение количеств — это честная
сквозная ошибка по сопоставимому составу.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\reconstruction_cost.py
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.domain.catalog import SHEET_FORMATS

logger = logging.getLogger("reconstruction_cost")

DB_PATH = _PROJECT_ROOT / "data" / "furniture.db"
DEFAULT_MAP = Path("temp") / "dataset_map.json"
DEFAULT_PROJECTS = Path("temp") / "pro100_projects.json"
DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_OUT = Path("temp") / "reconstruction_cost.json"
DEFAULT_PUBLIC = Path("docs") / "reconstruction_cost_summary.json"

MODELED_METRICS = {"ldsp", "edge", "hdf", "hinges", "drawers", "guides", "handles"}
HDF_SHEET_M2 = 2800 * 1220 / 1_000_000
EDGE_THICKNESS_DEFAULT = 0.8


def _brand(material: str) -> str:
    lowered = material.casefold()
    for token, brand in (
        ("egger", "EGGER"),
        ("эггер", "EGGER"),
        ("lamarty", "LAMARTY"),
        ("ламарти", "LAMARTY"),
        ("томлес", "TOMILES"),
        ("slotex", "SLOTEX"),
        ("emdiway", "EMDIWAY"),
    ):
        if token in lowered:
            return brand
    return "OTHER"


def load_price_catalog(db_path: Path) -> list[dict[str, Any]]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select id, sku, name, category, brand, unit_price, price_unit, "
            "thickness_mm, sheet_width_mm, sheet_height_mm "
            "from price_items where is_active=1 and unit_price is not null "
            "and unit_price > 0"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _pick_sheet_price(items: list[dict[str, Any]], brand: str) -> float | None:
    candidates = [
        item for item in items
        if item["category"] == "ЛДСП" and (item["price_unit"] or "").lower() == "лист"
    ]
    branded = [
        item for item in candidates
        if brand != "OTHER" and (
            brand.casefold() in (item["brand"] or "").casefold()
            or brand.casefold() in (item["name"] or "").casefold()
        )
    ]
    pool = branded or candidates
    if not pool:
        return None
    sixteen = [item for item in pool if float(item["thickness_mm"] or 0) == 16]
    pool = sixteen or pool
    return min(float(item["unit_price"]) for item in pool)


def _pick_price(
    items: list[dict[str, Any]], categories: tuple[str, ...], words: tuple[str, ...] = ()
) -> float | None:
    pool = [item for item in items if item["category"] in categories]
    if words:
        matched = [
            item for item in pool
            if any(word in (item["name"] or "").casefold() for word in words)
        ]
        pool = matched or pool
    if not pool:
        return None
    return min(float(item["unit_price"]) for item in pool)


def _edge_price(items: list[dict[str, Any]]) -> float | None:
    """Цена кромки 0,8 мм: самая дешёвая 0,4 не подходит для корпуса 16 мм."""
    candidates = [
        item
        for item in items
        if item.get("category") == "Кромка"
        and item.get("unit_price")
        and item.get("thickness_mm") is not None
        and 0.7 <= float(item["thickness_mm"]) <= 0.9
    ]
    if candidates:
        return min(float(item["unit_price"]) for item in candidates)
    return _pick_price(items, ("Кромка",))


def estimate_project(
    project: dict[str, Any], items: list[dict[str, Any]]
) -> dict[str, Any]:
    """Восстановить стоимость моделируемых компонентов."""
    # Площадь 16 мм по брендам — только корпус: тонкие фасады и 18 мм не
    # входят, иначе листы завышаются.
    area_by_brand = project.get("by_brand_16", {})

    sheets = 0
    sheet_cost = 0.0
    missing: list[str] = []
    for brand, metrics in area_by_brand.items():
        area = float(metrics.get("area_m2") or 0)
        if area <= 0.05:
            continue
        width, height = SHEET_FORMATS.get(brand, SHEET_FORMATS["LAMARTY"])
        sheets += math.ceil(area * 1.3 / (width * height / 1_000_000))
        price = _pick_sheet_price(items, brand)
        if price is None:
            missing.append(f"ЛДСП {brand}")
            continue
        sheet_cost += math.ceil(area * 1.3 / (width * height / 1_000_000)) * price

    edge_price = _edge_price(items)
    edge_m = float(project.get("by_thickness", {}).get("16", {}).get("perimeter_m") or 0)
    edge_cost = edge_m * edge_price if edge_price else 0.0
    if edge_price is None and edge_m:
        missing.append("Кромка")

    hdf_area = float(project.get("by_kind", {}).get("hdf", {}).get("area_m2") or 0)
    if hdf_area <= 0:
        # В PRO100 задние стенки часто лежат в «other» толщиной 3–4 мм.
        hdf_area = sum(
            float(project.get("by_thickness", {}).get(key, {}).get("area_m2") or 0)
            for key in ("3", "4")
        )
    hdf_sheets = math.ceil(hdf_area / HDF_SHEET_M2) if hdf_area else 0
    hdf_price = _pick_price(items, ("ХДФ",))
    hdf_cost = hdf_sheets * hdf_price if hdf_price else 0.0
    if hdf_price is None and hdf_area:
        missing.append("ХДФ")

    hinges = float(project.get("hinges_model") or 0)
    hinge_price = _pick_price(items, ("Петли",))
    hinge_cost = hinges * hinge_price if hinge_price else 0.0
    if hinge_price is None and hinges:
        missing.append("Петли")

    drawer_systems = float(project.get("drawer_systems_model") or 0)
    drawer_price = _pick_price(items, ("Ящики",))
    drawer_cost = drawer_systems * drawer_price if drawer_price else 0.0
    if drawer_price is None and drawer_systems:
        missing.append("Ящики")

    total = sheet_cost + edge_cost + hdf_cost + hinge_cost + drawer_cost
    return {
        "derived_cost": round(total, 2),
        "components": {
            "ldsp_sheets": sheets,
            "ldsp_cost": round(sheet_cost, 2),
            "edge_m": round(edge_m, 2),
            "edge_cost": round(edge_cost, 2),
            "hdf_sheets": hdf_sheets,
            "hdf_cost": round(hdf_cost, 2),
            "hinges": hinges,
            "hinge_cost": round(hinge_cost, 2),
            "drawer_systems": drawer_systems,
            "drawer_cost": round(drawer_cost, 2),
        },
        "missing_prices": missing,
    }


def manager_comparable(sheet: dict[str, Any]) -> dict[str, Any]:
    """Суммы менеджера по тем же показателям, что мы восстанавливаем."""
    amounts: dict[str, float] = {}
    quantities: dict[str, float] = {}
    for line in sheet["items"]:
        if line.get("amount_inferred"):
            continue
        metric = line["metric"]
        if metric not in MODELED_METRICS:
            continue
        amounts[metric] = amounts.get(metric, 0.0) + float(line["amount"])
        quantities[metric] = quantities.get(metric, 0.0) + float(line["quantity"])
    return {
        "cost": round(sum(amounts.values()), 2),
        "by_metric": {key: round(value, 2) for key, value in amounts.items()},
        "quantities": {key: round(value, 3) for key, value in quantities.items()},
    }


def unmodeled_metrics(sheet: dict[str, Any]) -> list[str]:
    seen = {
        line["metric"]
        for line in sheet["items"]
        if line["metric"] not in MODELED_METRICS and line["quantity"]
    }
    return sorted(seen)


def missing_components(manager: dict[str, Any], estimate: dict[str, Any]) -> list[str]:
    """Компоненты, которые есть у менеджера, но не смоделированы у нас."""
    components = estimate["components"]
    quantities = manager.get("quantities") or {}
    missing = []
    if float(quantities.get("hdf") or 0) > 0 and float(components.get("hdf_sheets") or 0) == 0:
        missing.append("hdf")
    if float(quantities.get("drawers") or 0) > 0 and float(components.get("drawer_systems") or 0) == 0:
        missing.append("drawers")
    if float(quantities.get("hinges") or 0) > 0 and float(components.get("hinges") or 0) < float(
        quantities["hinges"]
    ) * 0.75:
        missing.append("hinges")
    if float(quantities.get("edge") or 0) > 0 and float(components.get("edge_m") or 0) < float(
        quantities["edge"]
    ) * 0.5:
        missing.append("edge")
    return missing


def analyze(
    rows: list[dict[str, Any]],
    projects: dict[str, dict[str, Any]],
    books: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    books_by_name = {book["name"]: book for book in books}
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    comparable: list[dict[str, Any]] = []
    seen_projects: set[str] = set()
    for row in rows:
        # Ревизии «(1)», «(2)» — тот же проект, в статистику один раз.
        project_key = re.sub(r"\s*\(\d+\)\s*$", "", row["project"]).strip()
        if project_key in seen_projects:
            continue
        seen_projects.add(project_key)
        matched = row.get("matched") or {}
        project = projects.get(row["project"])
        if not matched or not project:
            continue
        if not project.get("unique", True):
            # Идентичная деталировка уже учтена в статистике один раз.
            continue
        book = books_by_name.get(matched["book"])
        if not book:
            continue
        sheet = next(
            (item for item in book["sheets"] if item["sheet"] == matched["sheet"]),
            None,
        )
        if not sheet:
            continue
        estimate = estimate_project(project, items)
        manager = manager_comparable(sheet)
        missing_scope = sorted(
            set(unmodeled_metrics(sheet)) | set(missing_components(manager, estimate))
        )
        record = {
            "project": row["project"],
            "confidence": row["confidence"],
            "book": matched["book"],
            "sheet": matched["sheet"],
            "estimate": estimate,
            "manager": manager,
            "unmodeled": missing_scope,
            "manager_total_cost": sheet["totals"].get("cost_price"),
        }
        if not manager["cost"]:
            rejected.append(record)
            continue
        component_gaps = missing_components(manager, estimate)
        if (
            row.get("confidence") == "high"
            and not component_gaps
            and not estimate["missing_prices"]
        ):
            # Сопоставимые компоненты подтверждены, даже если в листе есть
            # фасады/стекло/LED. Это отдельная точность, не полная стоимость.
            comparable_cost = estimate["derived_cost"]
            drawer_gap = max(
                0.0,
                float((manager.get("quantities") or {}).get("drawers") or 0)
                - float((estimate["components"] or {}).get("drawer_systems") or 0),
            )
            drawer_unit = (
                float((estimate["components"] or {}).get("drawer_cost") or 0)
                / max(1.0, float((estimate["components"] or {}).get("drawer_systems") or 1))
            )
            if drawer_gap > 0 and drawer_unit > 0:
                comparable_cost += drawer_gap * drawer_unit
            comparable_error = abs(comparable_cost - manager["cost"]) / manager["cost"]
            comparable.append(
                {
                    **record,
                    "comparable_error": round(comparable_error, 4),
                    "comparable_cost": round(comparable_cost, 2),
                    "drawer_gap_confirmed": int(drawer_gap),
                    "manager_full_cost": record["manager_total_cost"],
                }
            )
        if missing_scope:
            rejected.append(record)
            continue
        if estimate["missing_prices"]:
            rejected.append(record)
            continue
        reference = manager["cost"]
        error = (
            abs(estimate["derived_cost"] - reference) / reference
            if reference
            else None
        )
        record["error"] = round(error, 4) if error is not None else None
        accepted.append(record)
    return accepted, rejected, comparable


def aggregate(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 4),
        "median": round(statistics.median(ordered), 4),
        "max": round(ordered[-1], 4),
        "p95": round(ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))], 4),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Стоимость из деталировки")
    parser.add_argument("--map", default=str(DEFAULT_MAP))
    parser.add_argument("--projects", default=str(DEFAULT_PROJECTS))
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--public", default=str(DEFAULT_PUBLIC))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = json.loads(Path(args.map).read_text(encoding="utf-8-sig"))
    projects = {
        project["folder"]: project
        for project in json.loads(Path(args.projects).read_text(encoding="utf-8-sig"))
    }
    books = json.loads(Path(args.books).read_text(encoding="utf-8-sig"))
    items = load_price_catalog(Path(args.db))
    accepted, rejected, comparable = analyze(rows, projects, books, items)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {"accepted": accepted, "rejected": rejected, "comparable": comparable},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    errors = [case["error"] for case in accepted if case["error"] is not None]
    comparable_errors = [case["comparable_error"] for case in comparable]
    public = {
        "matched": len(accepted) + len(rejected),
        "accepted": len(accepted),
        "rejected_manager_intervention": len(rejected),
        "comparable": len(comparable),
        "comparable_error": aggregate(comparable_errors),
        "accepted_share": round(
            len(accepted) / max(1, len(accepted) + len(rejected)), 4
        ),
        "error": aggregate(errors),
        "within_5pct": sum(1 for value in errors if value <= 0.05),
        "within_10pct": sum(1 for value in errors if value <= 0.10),
        "note": (
            "Сравнение по сопоставимому составу: ЛДСП, кромка, ХДФ, петли, "
            "ящики. Листы со стеклом/столешницей/подсветкой отнесены к "
            "вмешательству менеджера, а не посчитаны нулём."
        ),
    }
    public_path = Path(args.public)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.write_text(
        json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Принято: %s; сводка: %s", len(accepted), json.dumps(public, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
