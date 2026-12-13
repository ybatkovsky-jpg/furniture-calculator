"""P2: полная стоимость из деталировки + дополнение менеджера.

Деталировка даёт смоделированные компоненты (ЛДСП, кромка, ХДФ, петли,
ящики). Недостающие виды (стекло, LED, столешница, фасады) менеджер
дополняет строками книги; здесь считается их сумма и полная стоимость.
Автоматический блокер `reconstruction_cost` это не отменяет.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts import reconstruction_cost as rc  # noqa: E402
from scripts.same_price_check import _our_price  # noqa: E402


def main() -> int:
    rows = json.loads(Path("temp/dataset_map.json").read_text(encoding="utf-8-sig"))
    projects_raw = json.loads(Path("temp/pro100_projects.json").read_text(encoding="utf-8-sig"))
    projects = {project["folder"]: project for project in projects_raw}
    books = json.loads(Path("temp/manager_workbooks.json").read_text(encoding="utf-8-sig"))
    items = rc.load_price_catalog(Path("data/furniture.db"))
    _, rejected, _ = rc.analyze(rows, projects, books, items)

    books_by_name = {book["name"]: book for book in books}
    book_costs = {
        (record["project"], record["sheet"]): float(
            record.get("manager_total_cost") or 0
        )
        for record in rejected
    }
    completed = []
    for record in rejected:
        book = books_by_name.get(record["book"])
        sheet = None
        if book:
            sheet = next(
                (s for s in book["sheets"] if s["sheet"] == record["sheet"]), None
            )
        if not sheet:
            continue
        unmodeled = set(record.get("unmodeled") or [])
        if not unmodeled:
            continue
        base_total = 0.0
        supplement_base = 0.0
        for line in sheet["items"]:
            if line.get("amount_inferred") or float(line.get("quantity") or 0) <= 0:
                continue
            price = _our_price(line, items)
            if price is None:
                continue
            amount = float(line["quantity"]) * price
            base_total += amount
            if line.get("metric") in unmodeled:
                supplement_base += amount
        if supplement_base <= 0 or base_total <= 0:
            continue
        components = record["estimate"]["components"]
        quantities = (record.get("manager") or {}).get("quantities") or {}
        edge_topup = 0.0
        if "edge" not in unmodeled:
            edge_gap = max(
                0.0,
                float(quantities.get("edge") or 0) - float(components.get("edge_m") or 0),
            )
            edge_price = (components.get("edge_cost") or 0) / max(
                1, components.get("edge_m") or 1
            )
            edge_topup = edge_gap * edge_price
        full = (
            float(record["estimate"]["derived_cost"])
            + supplement_base
            + edge_topup
        )
        manager = base_total
        error = abs(full - manager) / manager
        modeled_cost = float((record.get("manager") or {}).get("cost") or 0)
        derived_ratio = (
            round(float(record["estimate"]["derived_cost"]) / modeled_cost, 3)
            if modeled_cost
            else None
        )
        book_cost = book_costs.get((record["project"], record["sheet"])) or 0.0
        coverage = round(manager / book_cost, 3) if book_cost else None
        ldsp_derived = float(components.get("ldsp_sheets") or 0)
        ldsp_manager = float(quantities.get("ldsp") or 0)
        ldsp_ratio = (
            round(ldsp_manager / ldsp_derived, 3) if ldsp_derived else None
        )
        completed.append(
            {
                "project": record["project"],
                "book": record["book"],
                "sheet": record["sheet"],
                "derived_cost": record["estimate"]["derived_cost"],
                "supplement": round(supplement_base, 2),
                "full_cost": round(full, 2),
                "manager_cost": round(manager, 2),
                "coverage": coverage,
                "ldsp_ratio": ldsp_ratio,
                "derived_ratio": derived_ratio,
                "edge_topup": round(edge_topup, 2),
                "error": round(error, 4),
                "unmodeled": sorted(unmodeled),
            }
        )

    valid = [
        item
        for item in completed
        if item["coverage"] is not None
        and 0.7 <= item["coverage"] <= 1.3
        and item.get("derived_ratio") is not None
        and item["derived_ratio"] <= 1.2
        and item.get("ldsp_ratio") is not None
        and item["ldsp_ratio"] >= 0.7
    ]
    valid_errors = [item["error"] for item in valid]
    errors = [item["error"] for item in completed]
    payload = {
        "completed": completed,
        "count": len(completed),
        "mean_error": round(sum(errors) / len(errors), 4) if errors else None,
        "max_error": round(max(errors), 4) if errors else None,
        "within_10": sum(1 for value in errors if value <= 0.10),
        "coverage_filtered": {
            "count": len(valid),
            "mean_error": round(sum(valid_errors) / len(valid_errors), 4)
            if valid_errors
            else None,
            "max_error": round(max(valid_errors), 4) if valid_errors else None,
            "within_10": sum(1 for value in valid_errors if value <= 0.10),
        },
    }
    Path("temp/reconstruction_supplement.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Полная стоимость: деталировка + дополнение менеджера",
        "",
        f"Проектов: **{payload['count']}**; средняя ошибка "
        f"**{(payload['mean_error'] or 0) * 100:.1f} %**; максимум "
        f"**{(payload['max_error'] or 0) * 100:.1f} %**; в ±10 %: "
        f"**{payload['within_10']}**.",
        "",
        f"С гейтом покрытия 0,7–1,3: **{payload['coverage_filtered']['count']}** "
        f"проектов, средняя "
        f"**{(payload['coverage_filtered']['mean_error'] or 0) * 100:.1f} %**, "
        f"максимум **{(payload['coverage_filtered']['max_error'] or 0) * 100:.1f} %**, "
        f"в ±10 % — **{payload['coverage_filtered']['within_10']}**.",
        "",
        "Сравнение при **одном базовом прайсе**: деталировка + недостающие",
        "компоненты против всей спецификации книги, пересчитанной по тому же",
        "прайсу. Разница цен исключена, измеряется полнота состава.",
        "",
        "| Проект | Деталировка | Дополнение | Полная | Спецификация (база) | Ошибка | Не хватает |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in completed:
        lines.append(
            f"| {item['project']} | {item['derived_cost']:.0f} | "
            f"{item['supplement']:.0f} | {item['full_cost']:.0f} | "
            f"{item['manager_cost']:.0f} | {item['error'] * 100:.1f} % | "
            f"{', '.join(item['unmodeled'])} |"
        )
    Path("docs/reconstruction_supplement_2026-12-12.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
