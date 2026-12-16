"""Первый экономичный эксперимент sales-MVP на пяти архивных кухнях.

Сценарий A: внешние параметры, подтверждённые агрегатами архива
(габариты/раскладка — из КП; количество дверей/ящиков — из книги менеджера).
Сценарий B: те же внешние параметры в сыром виде из прошлого VLM-прогона КП.

Это пилот, а не окончательная коммерческая приёмка: скрытое наполнение
не сравнивается один-в-один, а часть данных имеет характер приближения.
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.sales_estimate import (
    default_sales_selection,
    estimate_sales_kitchen,
)
from app.services.sales_filling import propose_kitchen_filling

AI_RESULTS = ROOT / "docs" / "kp_vlm_results.json"
MANAGER_BOOKS = ROOT / "temp" / "manager_workbooks.json"
OUT = ROOT / "docs" / "sales_rules" / "SALES_MVP_EXPERIMENT_2026-12-16.json"

KITCHENS = (
    {
        "id": "K01",
        "project": "Кухня Полина",
        "kp_file": "КП Полина от 16.05.2026.pdf",
        "kp_page": 1,
        "manager_book": "Расчет с кухней 16.05.xlsx",
        "manager_sheet": "кухня лдсп еггер 16.05",
    },
    {
        "id": "K02",
        "project": "Кухня Истомина 23 УГЛОВАЯ",
        "kp_file": "коммерческое предложение по мебели от 29.06.pdf",
        "kp_page": 1,
        "manager_book": "кухня бюджетный.xlsx",
        "manager_sheet": "Кухня ЛКР",
    },
    {
        "id": "K03",
        "project": "Кухня со скрытыми ящиками",
        "kp_file": "КП Виктор и Юлия ЖК Дежнев.pdf",
        "kp_page": 1,
        "manager_book": "Расчет на всю кваритру.xlsx",
        "manager_sheet": "Кухня ETERNO+BLUM",
    },
    {
        "id": "K04",
        "project": "Кухня AGT 384",
        "kp_file": "КП ЖК Графит Иван от 19.03.26г.pdf",
        "kp_page": 1,
        "manager_book": "Расчет кухни.xlsx",
        "manager_sheet": "Кухня ЛДСП + МДФ бюджетная",
    },
    {
        "id": "K05",
        "project": "Кухня без верхних шкафов с витриной",
        "kp_file": "КП Кухня Галина и Дмитрий 01.04.2026г.pdf",
        "kp_page": 1,
        "manager_book": "Расчет кухонь.xlsx",
        "manager_sheet": "Кухня ЛДСП EGGER+ПВХ с вер (3)",
    },
)


def _manager_summary(book_name: str, sheet_name: str) -> dict[str, Any]:
    if not MANAGER_BOOKS.is_file():
        return {}
    books = json.loads(MANAGER_BOOKS.read_text(encoding="utf-8"))
    for book in books:
        if book.get("name") != book_name:
            continue
        for sheet in book.get("sheets") or []:
            if sheet.get("sheet") == sheet_name:
                return {
                    "summary": sheet.get("summary") or {},
                    "totals": sheet.get("totals") or {},
                }
    return {}


def _prior_ai(kp_file: str, page: int) -> tuple[list[dict[str, Any]], float | None]:
    rows = json.loads(AI_RESULTS.read_text(encoding="utf-8"))
    for row in rows:
        if row.get("file") == kp_file and row.get("page") == page:
            return list(row.get("modules") or []), row.get("kp_cash")
    return [], None


def _fronts(
    kind: str, width: float, height: float, doors: int, drawers: int,
    *, prefix: str,
) -> list[dict]:
    result = []
    for index in range(max(0, doors)):
        result.append({
            "id": f"{prefix}_d{index}",
            "kind": "lift" if kind == "lift" else "hinged",
            "width_mm": round(width / max(1, doors), 1),
            "height_mm": height,
        })
    for index in range(max(0, drawers)):
        result.append({
            "id": f"{prefix}_r{index}",
            "kind": "drawer",
            "width_mm": width,
            "height_mm": round(height / max(1, drawers), 1),
            "storage_class": "unknown",
        })
    return result


def _expand(modules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output = []
    for index, module in enumerate(modules):
        width = float(module.get("width") or 0)
        height = float(module.get("height") or 0)
        depth = float(module.get("depth") or 0)
        if width <= 0 or height <= 0 or depth <= 0:
            continue
        quantity = max(1, int(module.get("quantity") or 1))
        doors = int((module.get("facades") or {}).get("count") or 0)
        drawers = int((module.get("drawers") or {}).get("count") or 0)
        for copy in range(quantity):
            output.append({
                "id": f"m{index}_{copy}",
                "kind": str(module.get("type") or "unknown"),
                "width_mm": width,
                "height_mm": height,
                "depth_mm": depth,
                "shelves": module.get("shelves"),
                "fronts": _fronts(
                    "hinged", width, height, doors, drawers,
                    prefix=f"m{index}_{copy}",
                ),
            })
    return output


def _adjust(modules: list[dict[str, Any]], field: str, target: int) -> tuple[int, int]:
    """Изменить число дверей/ящиков на уровне внешних модулей."""
    if not modules:
        return 0, 0
    def count(module: dict) -> int:
        return sum(1 for front in module["fronts"] if front["kind"] == field)

    current = sum(count(module) for module in modules)
    delta = target - current
    if delta == 0:
        return current, 0
    eligible = [
        module for module in modules
        if module["kind"] not in {"lower_oven", "tall_fridge", "lower_sink"}
    ] or modules
    changed = 0
    if delta > 0:
        for index in range(delta):
            module = eligible[index % len(eligible)]
            doors = sum(1 for f in module["fronts"] if f["kind"] == "hinged")
            drawers = sum(1 for f in module["fronts"] if f["kind"] == "drawer")
            if field == "hinged":
                doors += 1
            else:
                drawers += 1
            module["fronts"] = _fronts(
                "hinged", module["width_mm"],
                module["height_mm"], doors, drawers,
                prefix=module["id"],
            )
            changed += 1
    else:
        for module in eligible:
            while delta < 0 and count(module) > 0:
                doors = sum(1 for f in module["fronts"] if f["kind"] == "hinged")
                drawers = sum(1 for f in module["fronts"] if f["kind"] == "drawer")
                if field == "hinged":
                    doors -= 1
                else:
                    drawers -= 1
                module["fronts"] = _fronts(
                    "hinged", module["width_mm"],
                    module["height_mm"], doors, drawers,
                    prefix=module["id"],
                )
                delta += 1
                changed += 1
    return current, changed


def run() -> dict[str, Any]:
    materials, hardware, price_book = default_sales_selection()
    result = []
    for kitchen in KITCHENS:
        raw, kp_cash = _prior_ai(kitchen["kp_file"], kitchen["kp_page"])
        scenario_b = _expand(raw)
        manager = _manager_summary(
            kitchen["manager_book"], kitchen["manager_sheet"]
        )
        summary = manager.get("summary") or {}
        target_doors = math.ceil(float(summary.get("hinges") or 0) / 2)
        target_drawers = int(summary.get("drawers") or 0)
        scenario_a = json.loads(json.dumps(scenario_b))
        _, door_changes = _adjust(scenario_a, "hinged", target_doors)
        _, drawer_changes = _adjust(scenario_a, "drawer", target_drawers)
        manager_actions = door_changes + drawer_changes

        rows = []
        for name, modules in (("A_manager", scenario_a), ("B_ai", scenario_b)):
            started = time.perf_counter()
            filling = propose_kitchen_filling(modules)
            estimate = estimate_sales_kitchen(
                modules,
                selected_materials=materials,
                selected_hardware=hardware,
                price_book=price_book,
                filling=filling,
            )
            rows.append({
                "scenario": name,
                "modules": len(modules),
                "doors": sum(
                    1 for m in modules for f in m["fronts"]
                    if f["kind"] == "hinged"
                ),
                "drawers": sum(
                    1 for m in modules for f in m["fronts"]
                    if f["kind"] == "drawer"
                ),
                "unresolved": len(filling["unresolved"]),
                "purposes": filling["purpose_counts"],
                "cost_price": round(
                    float(estimate.cost_breakdown.cost_price), 2
                ),
                "final_cash": round(
                    float(estimate.cost_breakdown.final_cash), 2
                ),
                "can_issue_kp": bool(estimate.can_issue_kp),
                "final_kp_allowed": False,
                "missing_prices": list(estimate.missing_prices),
                "manager_actions_to_match_A": (
                    manager_actions if name == "B_ai" else 0
                ),
                "seconds": round(time.perf_counter() - started, 3),
            })
        result.append({
            "id": kitchen["id"],
            "project": kitchen["project"],
            "sources": {
                "kp": kitchen["kp_file"],
                "manager_book": kitchen["manager_book"],
                "manager_sheet": kitchen["manager_sheet"],
            },
            "manager": {
                "hinges": summary.get("hinges"),
                "drawers": summary.get("drawers"),
                "cash": (manager.get("totals") or {}).get("cash"),
                "kp_cash": kp_cash,
            },
            "manager_actions_transition_B_to_A": manager_actions,
            "scenarios": rows,
        })
    report = {
        "schema_version": "sales-mvp-experiment-1.0",
        "status": "first_pilot_not_final_acceptance",
        "note": (
            "Сценарий A: внешние параметры из КП + агрегаты книги менеджера; "
            "B: сырой прошлый VLM-прогон КП. Цены и финансовая политика "
            "не менялись; скрытое наполнение — предложение."
        ),
        "manager_time_measured": False,
        "manager_time_note": (
            "Время менеджера не замерялось; фиксируется число действий "
            "B→A и время расчётного скрипта."
        ),
        "kitchens": result,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return report


if __name__ == "__main__":
    run()
