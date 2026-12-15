"""Построчная сверка деталировки и разложение финансового отклонения.

Исходные файлы читаются локально из игнорируемых каталогов; в отчёт
попадают только анонимные идентификаторы REAL-01…03 и агрегаты.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from openpyxl import load_workbook

from app.services.importing.pro100_importer import parse_details_line

CASES = {
    "REAL-01": {
        "order": "ORDER_02",
        "details": (
            ROOT / "docs/pro100_reports/"
            "Кухня Истомина 23 УГЛОВАЯ/details.txt"
        ),
        "workbook": (
            ROOT / "Olga_project/Елена Истомина/кухня бюджетный.xlsx"
        ),
        "sheet": "Кухня ЛКР",
    },
    "REAL-02": {
        "order": "ORDER_03",
        "details": (
            ROOT / "docs/pro100_reports/"
            "Кухня со скрытыми ящиками/details.txt"
        ),
        "workbook": (
            ROOT / "Olga_project/Виктор и Юлия ЖК Дежнев/"
            "Расчет на всю кваритру.xlsx"
        ),
        "sheet": "Кухня ETERNO+BLUM",
    },
    "REAL-03": {
        "order": "ORDER_04",
        "details": (
            ROOT / "docs/pro100_reports/Санузел Полина/details.txt"
        ),
        "workbook": (
            ROOT / "Olga_project/Алина дизайнер/Расчет 16.05.xlsx"
        ),
        "sheet": "Санузел AGT",
    },
}


def norm(value: Any) -> str:
    text = str(value or "").replace("\ufeff", "").replace("ё", "е")
    return re.sub(r"\s+", " ", text.strip().casefold())


def family(material: str) -> str:
    value = material.casefold()
    if any(token in value for token in ("техника", "мойк", "духов", "вароч", "холодил", "вытяж", "посудом", "стиральн", "сушильн")):
        return "equipment"
    if any(token in value for token in ("искусственный камень", "камень", "кварц", "столешниц")):
        return "stone"
    if any(token in value for token in ("покрытия", "металл")):
        return "other"
    if any(token in value for token in ("стекл", "gls", "glass")):
        return "glass"
    if any(token in value for token in ("хдф", "лдвп", "двп", "hdf", "ldvp")):
        return "hdf"
    if any(token in value for token in ("фасад", "f/", "мдф", "лмдф", "egger", "agt", "ivego", "evosoft", "evogloss", "eterno", "sm`art", "emdiway", "цвета")):
        return "facade"
    if any(token in value for token in ("лдсп", "ldsp", "lamarty")):
        return "ldsp"
    return "unknown"


def purchase_category(name: str) -> str:
    value = name.casefold()
    if any(token in value for token in (
        "техник", "духов", "вароч", "мойк", "холодил", "вытяж",
        "посудом", "свч", "микровол", "стиральн", "сушильн",
        "bosch", "hansa", "maunfeld",
    )):
        return "equipment"
    if any(token in value for token in (
        "петл", "ручк", "ящик", "tandem", "legrabox", "направ",
        "креп", "конфирм", "шуруп", "гвозд", "полкодерж",
        "ножк", "опор", "доводчик", "газлифт", "механизм",
        "blum", "hettich", "boyard", "firmax", "kuppersberg",
    )):
        return "hardware"
    if any(token in value for token in (
        "лдсп", "мдф", "хдф", "лдвп", "двп", "кромк", "egger",
        "lamarty", "extravert", "evogloss", "evosoft", "emdiway",
        "ivego", "agt", "eterno", "стекл", "столешниц", "камень",
        "плит", "фасад", "профиль", "цоколь", "слotex", "slotex",
    )):
        return "materials"
    return "other"


def parse_original_purchase(
    workbook: Path, sheet: str
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    book = load_workbook(workbook, data_only=True, read_only=True)
    worksheet = book[sheet]
    rows = []
    categories: dict[str, float] = defaultdict(float)
    for index in range(1, worksheet.max_row + 1):
        name = worksheet.cell(index, 1).value
        if name and str(name).strip() == "РАСЧЁТ СТОИМОСТИ":
            break
        price = worksheet.cell(index, 4).value
        quantity = worksheet.cell(index, 5).value
        amount = worksheet.cell(index, 6).value
        if not isinstance(amount, (int, float)) or abs(float(amount)) < 0.005:
            continue
        if not name or not str(name).strip():
            continue
        text = str(name).strip()
        category = purchase_category(text)
        rows.append({
            "line": index,
            "name": text,
            "price": float(price) if isinstance(price, (int, float)) else None,
            "quantity": float(quantity) if isinstance(quantity, (int, float)) else None,
            "amount": round(float(amount), 2),
            "category": category,
        })
        categories[category] += float(amount)
    book.close()
    return rows, {key: round(value, 2) for key, value in categories.items()}


def parse_original_details(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(),
        start=1,
    ):
        parsed = parse_details_line(line.lstrip("\ufeff"))
        if not parsed:
            continue
        thickness = float(parsed["thickness_mm"] or 0)
        width = float(parsed["width_mm"] or 0)
        height = float(parsed["height_mm"] or 0)
        material = str(parsed.get("material") or "")
        if not (2 <= thickness <= 60 and width <= 3200 and height <= 3200):
            continue
        if material.startswith("Покрытия"):
            continue
        panel_family = family(material)
        if (
            panel_family == "facade"
            and "цвета" in material.casefold()
            and thickness <= 16
        ):
            panel_family = "ldsp"
        rows.append({
            "line": line_number,
            "name": str(parsed.get("name") or ""),
            "long_mm": round(max(width, height), 2),
            "short_mm": round(min(width, height), 2),
            "thickness_mm": round(thickness, 2),
            "quantity": int(parsed.get("quantity") or 0),
            "material": material,
            "family": panel_family,
        })
    return rows


def parse_calculated_panels(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    products = (
        (result.get("estimate") or {})
        .get("specification", {})
        .get("products", [])
    )
    for product in products:
        for panel in product.get("panels") or []:
            length = float(panel.get("length_mm") or 0)
            width = float(panel.get("width_mm") or 0)
            thickness = float(panel.get("thickness_mm") or 0)
            material = str(panel.get("material") or "")
            rows.append({
                "module": product.get("article"),
                "product": product.get("name"),
                "name": panel.get("name"),
                "long_mm": round(max(length, width), 2),
                "short_mm": round(min(length, width), 2),
                "thickness_mm": round(thickness, 2),
                "quantity": int(panel.get("quantity") or 1),
                "material": material,
                "family": family(material),
            })
    return rows


def signature(row: dict[str, Any]) -> tuple:
    return (
        row["family"],
        round(row["long_mm"], 1),
        round(row["short_mm"], 1),
        round(row["thickness_mm"], 1),
    )


def compare_specs(
    original: list[dict[str, Any]], calculated: list[dict[str, Any]]
) -> dict[str, Any]:
    furniture_families = {"ldsp", "hdf", "facade", "glass", "stone", "unknown"}
    original_rows = []
    for row in original:
        if row["family"] not in furniture_families:
            continue
        if not row["name"] and row["family"] == "unknown":
            continue
        original_rows.append(row)
    original_groups = defaultdict(lambda: {"quantity": 0, "lines": []})
    for row in original_rows:
        key = signature(row)
        original_groups[key]["quantity"] += row["quantity"]
        original_groups[key]["lines"].append(row["line"])
    calculated_groups = defaultdict(lambda: {"quantity": 0, "rows": []})
    for row in calculated:
        if row["family"] not in furniture_families:
            continue
        key = signature(row)
        calculated_groups[key]["quantity"] += row["quantity"]
        calculated_groups[key]["rows"].append(row)
    matched = []
    unmatched_original = []
    unmatched_calculated = []
    for key, value in original_groups.items():
        if key in calculated_groups:
            calc = calculated_groups[key]
            matched.append({
                "signature": list(key),
                "original_quantity": value["quantity"],
                "calculated_quantity": calc["quantity"],
                "delta_quantity": calc["quantity"] - value["quantity"],
                "original_lines": value["lines"][:20],
                "calculated_rows": len(calc["rows"]),
            })
        else:
            unmatched_original.append({
                "signature": list(key),
                "original_quantity": value["quantity"],
                "lines": value["lines"][:20],
            })
    for key, value in calculated_groups.items():
        if key not in original_groups:
            unmatched_calculated.append({
                "signature": list(key),
                "calculated_quantity": value["quantity"],
                "rows": value["rows"][:20],
            })
    nearest = []
    for row in original_rows:
        if not calculated:
            break
        best = min(
            calculated,
            key=lambda candidate: (
                abs(candidate["long_mm"] - row["long_mm"])
                + abs(candidate["short_mm"] - row["short_mm"])
                + abs(candidate["thickness_mm"] - row["thickness_mm"])
            ),
        )
        distance = round(
            abs(best["long_mm"] - row["long_mm"])
            + abs(best["short_mm"] - row["short_mm"])
            + abs(best["thickness_mm"] - row["thickness_mm"]), 2,
        )
        same_signature = signature(best) == signature(row)
        nearest.append({
            "original_line": row["line"],
            "original": [
                row["family"], row["long_mm"], row["short_mm"],
                row["thickness_mm"],
            ],
            "calculated": [
                best["family"], best["long_mm"], best["short_mm"],
                best["thickness_mm"],
            ],
            "distance_mm": distance,
            "exact": same_signature,
        })
    nearest.sort(key=lambda item: item["distance_mm"])
    original_qty = sum(row["quantity"] for row in original_rows)
    calc_qty = sum(row["quantity"] for row in calculated)
    matched_qty_original = sum(row["original_quantity"] for row in matched)
    matched_qty_calc = sum(row["calculated_quantity"] for row in matched)
    # Площадь панелей для финансового разложения.
    original_area = sum(
        row["long_mm"] * row["short_mm"] * row["quantity"]
        for row in original_rows
        if row["family"] in {"ldsp", "hdf", "facade", "unknown"}
    ) / 1_000_000
    calculated_area = sum(
        row["long_mm"] * row["short_mm"] * row["quantity"]
        for row in calculated
        if row["family"] in {"ldsp", "hdf", "facade", "unknown"}
    ) / 1_000_000
    return {
        "original_panel_rows": len(original_rows),
        "calculated_panel_rows": len(calculated),
        "original_piece_quantity": original_qty,
        "calculated_piece_quantity": calc_qty,
        "matched_signature_groups": len(matched),
        "matched_original_pieces": matched_qty_original,
        "matched_calculated_pieces": matched_qty_calc,
        "unmatched_original_groups": len(unmatched_original),
        "unmatched_calculated_groups": len(unmatched_calculated),
        "nearest_within_5mm": sum(
            1 for item in nearest if item["distance_mm"] <= 5
        ),
        "nearest_within_20mm": sum(
            1 for item in nearest if item["distance_mm"] <= 20
        ),
        "original_panel_area_m2": round(original_area, 3),
        "calculated_panel_area_m2": round(calculated_area, 3),
        "matches": matched[:120],
        "unmatched_original": unmatched_original[:120],
        "unmatched_calculated": unmatched_calculated[:120],
        "nearest_matches": nearest[:120],
    }


def decompose_financial(
    original_rows: list[dict[str, Any]],
    original_categories: dict[str, float],
    calculated_lines: list[dict[str, Any]],
) -> dict[str, Any]:
    calculated_categories: dict[str, float] = defaultdict(float)
    calculated_by_name: dict[str, dict[str, float]] = {}
    for line in calculated_lines:
        amount = float(line.get("amount_rub") or 0)
        quantity = float(line.get("quantity") or 0)
        unit_price = float(line.get("unit_price_rub") or 0)
        category = str(line.get("price_category") or "")
        if category in {"ЛДСП", "ХДФ", "МДФ плиты", "Кромка", "Стекло"}:
            bucket = "materials"
        elif category in {"Петли", "Ручки", "Крепёж", "Направляющие", "Ящики"}:
            bucket = "hardware"
        else:
            bucket = "other"
        calculated_categories[bucket] += amount
        key = norm(line.get("price_name") or line.get("source"))
        group = calculated_by_name.setdefault(key, {
            "amount": 0.0, "quantity": 0.0, "amount_by_unit": 0.0,
            "bucket": bucket,
        })
        group["amount"] += amount
        group["quantity"] += quantity
        group["amount_by_unit"] += amount
    original_by_name: dict[str, dict[str, float]] = {}
    for row in original_rows:
        key = norm(row["name"])
        group = original_by_name.setdefault(key, {
            "amount": 0.0, "quantity": 0.0,
            "bucket": row["category"],
        })
        group["amount"] += row["amount"]
        if row["quantity"] is not None:
            group["quantity"] += row["quantity"]
    matched = []
    matched_quantity_effect = 0.0
    matched_price_effect = 0.0
    matched_names = set(original_by_name) & set(calculated_by_name)
    for name in sorted(matched_names):
        original = original_by_name[name]
        calculated = calculated_by_name[name]
        if not original["quantity"] or not calculated["quantity"]:
            continue
        org_unit = original["amount"] / original["quantity"]
        calc_unit = calculated["amount"] / calculated["quantity"]
        quantity_effect = (calculated["quantity"] - original["quantity"]) * org_unit
        price_effect = (calc_unit - org_unit) * calculated["quantity"]
        matched_quantity_effect += quantity_effect
        matched_price_effect += price_effect
        matched.append({
            "name": name,
            "original_quantity": original["quantity"],
            "calculated_quantity": calculated["quantity"],
            "original_unit_price": round(org_unit, 4),
            "calculated_unit_price": round(calc_unit, 4),
            "quantity_effect": round(quantity_effect, 2),
            "price_effect": round(price_effect, 2),
            "amount_delta": round(
                calculated["amount"] - original["amount"], 2
            ),
        })
    # Несопоставимые позиции: разница по категориям, исключая matched.
    original_matched_amount = sum(
        original_by_name[name]["amount"] for name in matched_names
    )
    calculated_matched_amount = sum(
        calculated_by_name[name]["amount"] for name in matched_names
    )
    original_unmatched_by_bucket: dict[str, float] = defaultdict(float)
    calculated_unmatched_by_bucket: dict[str, float] = defaultdict(float)
    for name, group in original_by_name.items():
        if name in matched_names:
            continue
        original_unmatched_by_bucket[group["bucket"]] += group["amount"]
    for name, group in calculated_by_name.items():
        if name in matched_names:
            continue
        calculated_unmatched_by_bucket[group["bucket"]] += group["amount"]
    original_total = sum(row["amount"] for row in original_rows)
    calculated_total = sum(
        float(line.get("amount_rub") or 0) for line in calculated_lines
    )
    total_delta = calculated_total - original_total
    unmatched_materials = (
        calculated_unmatched_by_bucket.get("materials", 0)
        - original_unmatched_by_bucket.get("materials", 0)
    )
    unmatched_hardware = (
        calculated_unmatched_by_bucket.get("hardware", 0)
        - original_unmatched_by_bucket.get("hardware", 0)
    )
    unmatched_other = (
        calculated_unmatched_by_bucket.get("other", 0)
        - original_unmatched_by_bucket.get("other", 0)
        - (
            calculated_unmatched_by_bucket.get("equipment", 0)
            - original_unmatched_by_bucket.get("equipment", 0)
        )
    )
    # equipment складываем в other для прозрачного остатка состава.
    unmatched_composition = (
        calculated_unmatched_by_bucket.get("other", 0)
        + calculated_unmatched_by_bucket.get("equipment", 0)
        - original_unmatched_by_bucket.get("other", 0)
        - original_unmatched_by_bucket.get("equipment", 0)
    )
    accounted = (
        matched_quantity_effect + matched_price_effect
        + unmatched_materials + unmatched_hardware + unmatched_composition
    )
    residual = total_delta - accounted
    return {
        "original_total": round(original_total, 2),
        "calculated_total": round(calculated_total, 2),
        "total_delta": round(total_delta, 2),
        "decomposition": {
            "quantity_effect_matched": round(matched_quantity_effect, 2),
            "price_effect_matched": round(matched_price_effect, 2),
            "materials_unmatched": round(unmatched_materials, 2),
            "hardware_unmatched": round(unmatched_hardware, 2),
            "composition_equipment_other": round(unmatched_composition, 2),
            "residual_not_allocated": round(residual, 2),
        },
        "original_categories": {
            key: round(value, 2)
            for key, value in original_categories.items()
        },
        "calculated_categories": {
            key: round(value, 2)
            for key, value in calculated_categories.items()
        },
        "matched_items": matched,
        "matched_original_amount": round(original_matched_amount, 2),
        "matched_calculated_amount": round(calculated_matched_amount, 2),
    }


def main() -> int:
    report = {
        "note": (
            "Исходные деталировки и менеджерские сметы читаются локально; "
            "в отчёте только анонимные REAL-01…03. Суммы — закупка, "
            "не окончательная цена клиенту."
        ),
        "projects": [],
    }
    for project_id, config in CASES.items():
        result_path = (
            ROOT / "docs/bazis/working_library/orders"
            / project_id / f"{project_id}_RESULT.json"
        )
        result = json.loads(result_path.read_text(encoding="utf-8"))
        original_details = parse_original_details(config["details"])
        calculated_panels = parse_calculated_panels(result)
        spec = compare_specs(original_details, calculated_panels)
        original_purchase, original_categories = parse_original_purchase(
            config["workbook"], config["sheet"]
        )
        calculated_lines = (
            (result.get("estimate") or {})
            .get("procurement", {})
            .get("lines", [])
        )
        financial = decompose_financial(
            original_purchase, original_categories, calculated_lines
        )
        original_order = next(
            row for row in json.loads(
                (ROOT / "docs/bazis/working_library"
                 / "ORDER_ACCEPTANCE_10_2026-12-15.json").read_text(
                    encoding="utf-8"
                )
            )["rows"]
            if row["id"] == config["order"]
        )
        report["projects"].append({
            "project_id": project_id,
            "independent_order_id": config["order"],
            "details": spec,
            "financial": financial,
            "independent": {
                "manager_purchase": original_order["purchase_cost"]["manager_cost_price"],
                "manager_cash": original_order["final_price"]["manager_cash"],
                "panel_rows": original_order["detailing"]["panel_rows"],
            },
            "library": {
                "purchase_known": result["estimate"]["financial"]["purchase_known"],
                "diagnostic_cash": result["estimate"]["financial"]["final_cash"],
                "client_price_available": result["estimate"]["client_price"]["available"],
            },
            "library_substitutions": [
                {
                    "module_id": row.get("module_id"),
                    "original": "PRO100-original (точный ID в деталировке не сохранён)",
                    "selected_library": row.get("selected_construction_id"),
                    "substitution_recorded": bool(
                        row.get("substitution")
                    ),
                    "approved_in_input": (
                        row.get("substitution", {}).get("approved")
                        if row.get("substitution") else None
                    ),
                }
                for row in result.get("plan", {}).get("modules", [])
            ],
        })
    output = (
        ROOT / "docs/bazis/working_library"
        / "REAL_RECONCILIATION_2026-12-16.json"
    )
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    summary = []
    for project in report["projects"]:
        summary.append({
            "project_id": project["project_id"],
            "spec": {
                key: project["details"][key]
                for key in (
                    "original_panel_rows", "calculated_panel_rows",
                    "original_piece_quantity", "calculated_piece_quantity",
                    "matched_signature_groups",
                    "matched_original_pieces",
                    "matched_calculated_pieces",
                    "unmatched_original_groups",
                    "unmatched_calculated_groups",
                    "original_panel_area_m2",
                    "calculated_panel_area_m2",
                )
            },
            "financial": {
                "original_total": project["financial"]["original_total"],
                "calculated_total": project["financial"]["calculated_total"],
                "total_delta": project["financial"]["total_delta"],
                "decomposition": project["financial"]["decomposition"],
                "original_categories": project["financial"]["original_categories"],
                "calculated_categories": project["financial"]["calculated_categories"],
            },
        })
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
