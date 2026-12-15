"""Рабочая библиотека конструкций: спецификация, раскрой, версии и приёмка.

Источник цен — локальная база материалов БАЗИС «2023MKG.xlsx» / «2023F.xlsx»
и проектный каталог, зафиксированные в ``library_price_catalog.json``.
Рабочая БД, финансовая политика и библиотечные оригиналы не изменяются.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.domain.nesting import nest_parts_guillotine

ROOT = Path(__file__).resolve().parents[2]
LIBRARY_DIR = ROOT / "docs" / "bazis" / "working_library"
CATALOG_PATH = LIBRARY_DIR / "library_price_catalog.json"
LIBRARY_PATH = LIBRARY_DIR / "library.json"

MATERIAL_ARTICLES = {
    "ЛДСП Lamarty 16мм\rLDSP/16-Lamarty": "Lamarty/16s",
    "ЛДСП 16мм\rLDSP/16": "Lamarty/16s",
    "Фасад 16мм\rF/16": "F/16",
    "Фасад 18мм\rF/18": "F/18",
    "Фасад 19мм\rF/19": "F/19",
    "ЛДВП 04мм\rLDVP/04": "LDVP/04",
    "Стекло 05мм\rGls/05": "Gls/05",
    "Стекло 04мм\rGls/04": "Gls/04",
}
PROFILE_ARTICLES = {
    "MODUS профиль-ручка KB93 врезной, без подсветки\rKB93": "KB93",
    "Профиль 108 стеклодержатель\rPPG108G": "PPG108G",
}
SHEET_FORMATS = {
    "Lamarty/16s": (2750, 1830),
    "F/16": (2800, 1220),
    "F/18": (2800, 1220),
    "F/19": (2800, 1220),
    "LDVP/04": (2800, 2070),
    "Gls/05": (2000, 3300),
    "Gls/04": (2000, 3300),
}
SHEET_COMPONENT = {
    "Lamarty/16s": "material",
    "LDVP/04": "material",
    "F/16": "facade",
    "F/18": "facade",
    "F/19": "facade",
    "Gls/05": "hardware",
    "Gls/04": "hardware",
}
PROFILE_COMPONENT = {"KB93": "hardware", "PPG108G": "hardware"}

HARDWARE_RULES = {
    "L1": {
        "Петля накладная, чашка петли": {"article": "PS0"},
        "Ручка-скоба 96мм RS/96": {
            "article": "BH.04.096.PC",
            "library_article": "RS/96",
            "substitution": True,
        },
        "Ножка пластик Н100 с клипсой NPH100K": {"article": "NPH100K"},
        "Ножка пластик Н100 NPH100": {"article": "NPH100"},
        "Евровинт 7х50 EK-7x50": {"article": "EK-7x50"},
        "Фиксатор задней стенки FZS": {"article": "FZS"},
        "Шуруп 4х25 S-4x25": {"article": "S-4x25"},
        "Гвоздь 2х20 Gv-2x20": {"article": "Gv-2x20"},
        "Полкодержатель ЛДСП PL-D5x9": {"article": "PL-D5x9"},
        "Демпфер силиконовый DS": {"article": "DS"},
    },
    "U1": {
        "Петля накладная, чашка петли": {"article": "PS0"},
        "Навес регулируемый лв NRL": {"article": "NRL"},
        "Навес регулируемый пр NRR": {"article": "NRR"},
        "Евровинт 7х50 EK-7x50": {"article": "EK-7x50"},
        "Фиксатор задней стенки FZS": {"article": "FZS"},
        "Полкодержатель стекло PG-D5x9": {"article": "PG-D5x9"},
        "Демпфер силиконовый DS": {"article": "DS"},
    },
}
IGNORED_HARDWARE_COMPONENTS = {
    "Линия стыка",
    "Габаритная рамка",
    "3x2",
    "5",
    "5x34",
    "8",
    "35x12",
    "5x9",
    "Петля накладная, ответная планка",
    "Петля накладная, плечо петли",
    "Петля накладная, поворот",
    "Плечо петли",
    "Поворот",
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _norm(value: Any) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())


def load_price_catalog(path: Path | None = None) -> dict:
    target = path or CATALOG_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def load_library(path: Path | None = None) -> dict:
    target = path or LIBRARY_PATH
    if not target.is_file():
        return {"schema_version": 1, "constructions": [], "journal": []}
    return json.loads(target.read_text(encoding="utf-8"))


def save_library(library: dict, path: Path | None = None) -> None:
    target = path or LIBRARY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(library, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def append_journal(
    library: dict,
    *,
    action: str,
    construction_id: str | None = None,
    version: int | None = None,
    actor: dict | None = None,
    details: dict | None = None,
) -> dict:
    entry = {
        "action": action,
        "construction_id": construction_id,
        "version": version,
        "actor": actor or {"type": "automation", "id": "working-library"},
        "details": details or {},
        "at": (details or {}).get("at"),
    }
    library.setdefault("journal", []).append(entry)
    return entry


def _price_row(catalog: dict, article: str) -> dict:
    row = (catalog.get("rows") or {}).get(article)
    if not row:
        raise KeyError(f"Нет цены/артикула в локальном каталоге: {article}")
    return row


def _price(catalog: dict, article: str) -> tuple[float, str, str]:
    row = _price_row(catalog, article)
    value = row.get("Стоимость")
    if value is None:
        raise ValueError(f"Нет цены для {article}")
    return float(value), str(row.get("Единица измерения") or ""), str(
        row.get("Наименование материала") or article
    )


def _edge_lengths(panels: list[dict]) -> dict[str, float]:
    lengths: dict[str, float] = defaultdict(float)
    for panel in panels:
        contour = panel.get("contour") or []
        for butt in panel.get("butts") or []:
            elem = butt.get("elem")
            if elem is None or not (0 <= int(elem) < len(contour)):
                continue
            material = str(butt.get("material") or "")
            article = material.rsplit("\r", 1)[-1].strip()
            if not article:
                continue
            lengths[article] += float(contour[int(elem)] or 0) / 1000.0
    return {key: round(value, 4) for key, value in lengths.items()}


def _nest(
    article: str,
    parts: list[dict],
) -> tuple[list[dict], float]:
    if not parts:
        return [], 0.0
    sheet_w, sheet_h = SHEET_FORMATS[article]
    objects = [
        SimpleNamespace(
            material=article,
            name=part["name"],
            width_mm=max(1, math.ceil(float(part["width_mm"]))),
            height_mm=max(1, math.ceil(float(part["height_mm"]))),
            quantity=1,
            grain_direction=None,
        )
        for part in parts
    ]
    result = nest_parts_guillotine(
        objects, sheet_sizes={article: (sheet_w, sheet_h)}
    )
    if result.unplaced:
        raise ValueError(
            f"Не размещены детали {article}: {len(result.unplaced)}"
        )
    layouts = []
    for layout in result.layouts:
        layouts.append({
            "sheet_index": layout.sheet_index,
            "width_mm": layout.width_mm,
            "height_mm": layout.height_mm,
            "used_area_m2": layout.used_area_m2,
            "parts": [
                {
                    "name": placed.name,
                    "x_mm": placed.x_mm,
                    "y_mm": placed.y_mm,
                    "width_mm": placed.width_mm,
                    "height_mm": placed.height_mm,
                    "rotated": placed.rotated,
                }
                for placed in layout.parts
            ],
        })
    return layouts, result.waste_percent


def build_purchase_spec(
    tree: dict,
    module_id: str,
    *,
    catalog: dict | None = None,
    policy: Any | None = None,
    job_id: str = "working-library",
) -> dict:
    """Построить полную закупочную спецификацию по фактическому дереву B3D."""
    catalog = catalog if catalog is not None else load_price_catalog()
    panels = list(tree.get("panels") or [])
    leaves = list(tree.get("leaves") or [])
    lines: list[dict] = []
    nesting: dict[str, dict] = {}
    components = {
        "material": 0.0,
        "edge": 0.0,
        "facade": 0.0,
        "hardware": 0.0,
        "countertop": 0.0,
    }

    panel_groups: dict[str, list[dict]] = defaultdict(list)
    profile_lengths: dict[str, float] = defaultdict(float)
    unmapped_panels: list[dict] = []
    for index, panel in enumerate(panels):
        material = str(panel.get("material") or "")
        article = MATERIAL_ARTICLES.get(material)
        if article is not None:
            width = panel.get("w")
            height = panel.get("h")
            if width is not None and height is not None:
                panel_groups[article].append({
                    "name": str(panel.get("name") or f"{module_id}-panel-{index}"),
                    "width_mm": float(width),
                    "height_mm": float(height),
                })
            continue
        profile_article = PROFILE_ARTICLES.get(material)
        if profile_article is not None:
            profile_lengths[profile_article] += float(panel.get("t") or 0) / 1000.0
            continue
        if material:
            unmapped_panels.append({
                "name": str(panel.get("name") or f"{module_id}-panel-{index}"),
                "material": material,
            })

    for article in sorted(panel_groups):
        parts = panel_groups[article]
        layouts, waste = _nest(article, parts)
        sheets = len(layouts)
        sheet_w, sheet_h = SHEET_FORMATS[article]
        unit_price, unit, name = _price(catalog, article)
        sheet_area = sheet_w * sheet_h / 1_000_000
        if article in {"Gls/04", "Gls/05"}:
            quantity = round(sum(
                float(part["width_mm"]) * float(part["height_mm"]) / 1_000_000
                for part in parts
            ), 4)
            unit = "м²"
            amount = round(quantity * unit_price, 2)
            cost_basis = "фактическая площадь деталей; раскрой показан отдельно"
            line_unit_price = unit_price
        else:
            quantity = float(sheets)
            unit = "лист"
            line_unit_price = round(sheet_area * unit_price, 2)
            amount = round(quantity * line_unit_price, 2)
            cost_basis = "число листов фактического раскроя × площадь листа × цена м²"
        lines.append({
            "kind": "sheet",
            "article": article,
            "name": name,
            "unit": unit,
            "quantity": quantity,
            "unit_price": line_unit_price,
            "catalog_unit_price_per_m2": unit_price,
            "amount_rub": amount,
            "component": SHEET_COMPONENT[article],
            "price_source": "2023MKG.xlsx",
            "sheet_format_mm": [sheet_w, sheet_h],
            "sheets": sheets,
            "used_area_m2": round(sum(
                float(part["width_mm"]) * float(part["height_mm"]) / 1_000_000
                for part in parts
            ), 4),
            "waste_percent": waste,
            "cost_basis": cost_basis,
            "parts": parts,
        })
        nesting[article] = {
            "sheet_format_mm": [sheet_w, sheet_h],
            "sheets": sheets,
            "waste_percent": waste,
            "layouts": layouts,
        }
        components[SHEET_COMPONENT[article]] += amount

    for article, length in sorted(_edge_lengths(panels).items()):
        unit_price, unit, name = _price(catalog, article)
        amount = round(length * unit_price, 2)
        lines.append({
            "kind": "edge",
            "article": article,
            "name": name,
            "unit": "м",
            "quantity": length,
            "unit_price": unit_price,
            "amount_rub": amount,
            "component": "edge",
            "price_source": "2023MKG.xlsx",
            "cost_basis": "длина кромки по Butts/ElemIndex фактического B3D",
        })
        components["edge"] += amount

    for article, length in sorted(profile_lengths.items()):
        unit_price, unit, name = _price(catalog, article)
        amount = round(length * unit_price, 2)
        lines.append({
            "kind": "profile",
            "article": article,
            "name": name,
            "unit": "м",
            "quantity": round(length, 4),
            "unit_price": unit_price,
            "amount_rub": amount,
            "component": PROFILE_COMPONENT[article],
            "price_source": "2023MKG.xlsx",
            "cost_basis": "длина выдавливания фактического B3D",
        })
        components[PROFILE_COMPONENT[article]] += amount

    leaf_counts = Counter(_norm(leaf.get("name")) for leaf in leaves)
    rules = HARDWARE_RULES.get(module_id, {})
    unmapped: list[dict] = []
    for name, count in leaf_counts.items():
        if name in IGNORED_HARDWARE_COMPONENTS:
            continue
        rule = rules.get(name)
        if rule is None:
            unmapped.append({"name": name, "quantity": count})
            continue
        article = rule["article"]
        unit_price, unit, article_name = _price(catalog, article)
        amount = round(count * unit_price, 2)
        line = {
            "kind": "hardware",
            "article": article,
            "name": article_name,
            "unit": "шт",
            "quantity": count,
            "unit_price": unit_price,
            "amount_rub": amount,
            "component": "hardware",
            "price_source": (
                "2023F.xlsx" if rule.get("substitution") else "2023MKG.xlsx"
            ),
            "library_component": name,
            "cost_basis": "фабричные узлы фактического B3D",
        }
        if rule.get("library_article"):
            line["library_article"] = rule["library_article"]
            line["substitution"] = True
        lines.append(line)
        components["hardware"] += amount
    purchase_total = round(sum(float(line["amount_rub"]) for line in lines), 2)
    result = {
        "module_id": module_id,
        "lines": lines,
        "nesting": nesting,
        "components": {key: round(value, 2) for key, value in components.items()},
        "purchase_total_rub": purchase_total,
        "unmapped_hardware": unmapped,
        "unmapped_panels": unmapped_panels,
        "complete": not unmapped and not unmapped_panels,
        "price_sources": ["2023MKG.xlsx", "2023F.xlsx"],
        "note": (
            "Крой/кромка/фурнитура получены из фактического B3D; "
            "процентные запасы листов не применялись."
        ),
    }
    if policy is not None:
        from app.services.bazis_tier_estimate import TIER_BY_KEY
        from app.services.order_calc import OrderProduct, calculate_order

        order = calculate_order(
            [OrderProduct(
                id=job_id,
                name=TIER_BY_KEY["base"][0],
                material_cost=components["material"],
                edge_cost=components["edge"],
                facade_cost=components["facade"],
                hardware_cost=components["hardware"],
                countertop_cost=components["countertop"],
            )],
            trips=1,
            delivery_per_trip=policy.delivery_fee_client,
            measurement_fee=policy.measurement_fee,
            policy=policy,
        )
        agg = order.aggregate
        result["financial"] = {
            "purchase_total": purchase_total,
            "manufacturing": agg.manufacturing,
            "installation": agg.installation,
            "design": agg.design,
            "overhead": agg.overhead,
            "subtotal": agg.subtotal,
            "profit": agg.profit,
            "furniture_cash": agg.furniture_cash,
            "final_cash": agg.final_cash,
            "final_noncash": agg.final_noncash,
            "policy_version": policy.version,
            "policy_source": policy.source,
        }
    return result


def build_combined_nesting(
    trees: list[dict],
    *,
    catalog: dict | None = None,
) -> dict:
    """Совместный раскрой нескольких принятых конструкций по общим артикулам."""
    catalog = catalog if catalog is not None else load_price_catalog()
    groups: dict[str, list[dict]] = defaultdict(list)
    for tree in trees:
        for index, panel in enumerate(tree.get("panels") or []):
            article = MATERIAL_ARTICLES.get(str(panel.get("material") or ""))
            if article is None or panel.get("w") is None or panel.get("h") is None:
                continue
            groups[article].append({
                "name": str(panel.get("name") or f"panel-{index}"),
                "width_mm": float(panel["w"]),
                "height_mm": float(panel["h"]),
            })
    result = {}
    total_sheets = 0
    total_cost = 0.0
    for article in sorted(groups):
        parts = groups[article]
        layouts, waste = _nest(article, parts)
        sheets = len(layouts)
        total_sheets += sheets
        sheet_w, sheet_h = SHEET_FORMATS[article]
        unit_price, _unit, name = _price(catalog, article)
        if article in {"Gls/04", "Gls/05"}:
            quantity = round(sum(
                part["width_mm"] * part["height_mm"] / 1_000_000
                for part in parts
            ), 4)
            amount = round(quantity * unit_price, 2)
            unit = "м²"
        else:
            quantity = float(sheets)
            line_price = round(sheet_w * sheet_h / 1_000_000 * unit_price, 2)
            amount = round(quantity * line_price, 2)
            unit_price = line_price
            unit = "лист"
        total_cost += amount
        result[article] = {
            "article": article,
            "name": name,
            "unit": unit,
            "quantity": quantity,
            "unit_price": unit_price,
            "amount_rub": amount,
            "sheets": sheets,
            "waste_percent": waste,
            "sheet_format_mm": [sheet_w, sheet_h],
            "layouts": layouts,
        }
    return {
        "articles": result,
        "sheets_total": total_sheets,
        "purchase_total_rub": round(total_cost, 2),
        "note": "Совместный раскрой L1+U1 по общим артикулам; без процентов запаса.",
    }


def canonical_json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=1)


def record_approval(
    library: dict,
    construction_id: str,
    *,
    version: int,
    role: str,
    identity: dict,
    evidence: str,
    b3d_sha256: str,
) -> dict:
    """Записать подтверждение только для авторизованной роли и версии."""
    if role not in {"manager", "technologist"}:
        raise ValueError("роль должна быть manager или technologist")
    if not identity.get("authorized") or not identity.get("id"):
        raise PermissionError("нужна авторизованная личность")
    if identity.get("role") != role:
        raise PermissionError("роль пользователя не совпадает с ролью подтверждения")
    if not evidence:
        raise ValueError("нужно evidence")
    constructions = library.setdefault("constructions", [])
    record = next(
        (item for item in constructions if item.get("id") == construction_id),
        None,
    )
    if record is None:
        raise KeyError(construction_id)
    if int(record.get("version") or 0) != int(version):
        raise ValueError("версия конструкции устарела")
    if str(record.get("b3d_sha256") or "") != b3d_sha256:
        raise ValueError("B3D не совпадает с принятой версией")
    approvals = record.setdefault("approvals", {})
    if role in approvals:
        raise ValueError("эта роль уже подтвердила версию")
    approvals[role] = {
        "user_id": identity["id"],
        "role": role,
        "at": identity.get("at"),
        "version": version,
        "b3d_sha256": b3d_sha256,
        "evidence": evidence,
    }
    record.setdefault("journal", []).append({
        "action": "approval",
        "role": role,
        "user_id": identity["id"],
        "version": version,
        "b3d_sha256": b3d_sha256,
        "evidence": evidence,
        "at": identity.get("at"),
    })
    complete = {"manager", "technologist"} <= set(approvals)
    record["approval_status"] = "approved" if complete else "pending"
    record["status"] = "approved" if complete else (
        record.get("status") or "technologically_verified"
    )
    return record


__all__ = [
    "CATALOG_PATH",
    "LIBRARY_PATH",
    "append_journal",
    "build_combined_nesting",
    "build_purchase_spec",
    "canonical_json",
    "load_library",
    "load_price_catalog",
    "record_approval",
    "save_library",
]
