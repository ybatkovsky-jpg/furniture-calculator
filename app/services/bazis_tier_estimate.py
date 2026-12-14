"""Три комплектации для фактической деталировки БАЗИС.

Задача этапа 4: одна и та же деталировка (панели, кромки, комплекты
фурнитуры), посчитанная БАЗИС, оценивается в трёх комплектациях КП
(Стандарт / Премиум / VIP). Нового калькулятора здесь нет:

* количества берёт `build_procurement` (площадь панелей, раскрой листов,
  измеренная длина кромки, проверенные количества фурнитуры);
* цены комплектации — из того же каталога `variant_catalog` и правил
  `variant_tiers`, что и варианты КП;
* работы, прибыль, монтаж и доставка — `cost_calc.calculate_cost` по
  утверждённой политике;
* каноническая смета — `estimate_from_procurement` → `Estimate`.

Неизвестная позиция (например, кромка 43 мм или демпфер) не получает
нулевую цену: она попадает в `missing` и блокирует полный итог. Финансовые
блоки считаются от известной закупочной суммы и помечаются как неполные.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.domain.estimate import Estimate
from app.services.bazis_estimate_bridge import estimate_from_procurement
from app.services.bazis_procurement import build_procurement
from app.services.bazis_spec import BazisSpec
from app.services.cost_calc import calculate_cost
from app.services.financial_policy import policy_compliance_issues, policy_fingerprint
from app.services.pricing_policy import coerce_policy
from app.services.variant_catalog import Requirements, Rule, load_catalog, select_entry
from app.services.variant_tiers import TIER_BY_KEY

DEFAULT_SHEET_MM = (2800, 2070)  # формат по умолчанию, если у бренда его нет


def panel_role(material: str) -> str | None:
    """Роль панели по имени материала БАЗИС (не по цене)."""
    text = str(material or "").casefold()
    if "фасад" in text:
        return "facades"
    if "столешниц" in text:
        return "countertop"
    if "хдф" in text or "hdf" in text:
        return "hdf"
    if "лдсп" in text or "ldsp" in text or "дсп" in text:
        return "ldsp"
    return None


def select_tier(
    catalog: dict[str, list[dict]], tier_key: str, *, facade_thickness_mm: float | None = None
) -> dict[str, Any]:
    """Подобрать материалы комплектации по правилам ступени."""
    if tier_key not in TIER_BY_KEY:
        raise ValueError(f"неизвестная комплектация: {tier_key}")
    _, _, rules = TIER_BY_KEY[tier_key]
    requirements = Requirements(
        corpus_thickness_mm=16.0, facade_thickness_mm=facade_thickness_mm
    )
    return {
        role: select_entry(
            catalog.get(role, []), role, rules.get(role) or Rule(), requirements
        )
        for role in ("ldsp", "facades", "edge", "hinges", "drawers", "handles")
    }


def _item(
    *,
    item_id: int,
    name: str,
    price: float,
    unit: str,
    category: str,
    sku: str,
    thickness: float | None,
    sheet: tuple[int, int] | None = None,
    metadata: dict | None = None,
    status: str = "legacy",
) -> dict:
    return {
        "id": item_id,
        "internal_id": sku,
        "sku": sku,
        "manufacturer_sku": None,
        "supplier_sku": None,
        "name": name,
        "category": category,
        "brand": None,
        "unit_price": price,
        "price_unit": unit,
        "purchase_unit": unit,
        "calculation_unit": unit,
        "unit_conversion": 1,
        "thickness_mm": thickness,
        "sheet_width_mm": sheet[0] if sheet else None,
        "sheet_height_mm": sheet[1] if sheet else None,
        "grain_direction": "нет" if sheet else None,
        "metadata_json": metadata or {},
        "price_source": "tier",
        "price_date": None,
        "updated_at": None,
        "confirmation_status": status,
        "is_active": 1,
        "requires_manual_price": 0,
    }


def _edge_code(name: str) -> tuple[float | None, float | None]:
    import re

    match = re.search(r"\bK(\d{2})x(\d+)", str(name or ""), re.IGNORECASE)
    if not match:
        return None, None
    return int(match.group(1)) / 10, float(match.group(2))


def _synthetic_items(spec: BazisSpec, selections: dict[str, Any]) -> list[dict]:
    """Позиции прайса комплектации под точные имена материалов БАЗИС."""
    items: dict[str, dict] = {}
    next_id = 900000

    def add(name: str, **kwargs) -> None:
        nonlocal next_id
        if not name or name in items:
            return
        next_id += 1
        items[name] = _item(item_id=next_id, name=name, **kwargs)

    for product in spec.products:
        for panel in product.get("panels", []):
            material = str(panel.get("material") or "")
            role = panel_role(material)
            selection = selections.get(role or "")
            entry = selection.entry if selection else None
            if entry is None:
                continue
            thickness = panel.get("thickness_mm")
            if role == "ldsp":
                if thickness is not None and abs(float(thickness) - 16.0) > 0.01:
                    continue
                sheet = entry.sheet_format_mm or DEFAULT_SHEET_MM
                add(
                    material,
                    price=entry.price,
                    unit="лист",
                    category=entry.category or "ЛДСП",
                    sku=entry.article,
                    thickness=16.0,
                    sheet=sheet,
                )
            elif role == "facades":
                add(
                    material,
                    price=entry.price,
                    unit="м²",
                    category="Фасады",
                    sku=entry.article,
                    # Толщина в закупке — толщина панели CAD; цена комплектации
                    # задана за м². Смена толщины фасада помечается отдельно.
                    thickness=float(thickness) if thickness is not None else entry.thickness_mm,
                )
            # СТОЛЕШНИЦА и ХДФ: цена за метр/лист не сводится к площади панели
            # без подтверждённого правила — оставляем missing, не ноль.
            for edge in panel.get("edges") or []:
                edge_name = str(edge.get("name") or "")
                width = edge.get("width_mm")
                thickness_e = edge.get("thickness_mm")
                if width is None or thickness_e is None:
                    nominal_width = (edge.get("nominal_from_code") or {}).get("width_mm")
                    nominal_thickness = (edge.get("nominal_from_code") or {}).get("thickness_mm")
                    width = width if width is not None else nominal_width
                    thickness_e = thickness_e if thickness_e is not None else nominal_thickness
                if width is None or thickness_e is None:
                    width2, thick2 = _edge_code(edge_name)
                    width = width if width is not None else width2
                    thickness_e = thickness_e if thickness_e is not None else thick2
                edge_selection = selections.get("edge")
                edge_entry = edge_selection.entry if edge_selection else None
                if edge_entry is None:
                    continue
                # Кромка 43 мм не подменяется 19-мм позицией.
                if abs(float(width or 0) - 19.0) > 0.01 or abs(float(thickness_e or 0) - 0.4) > 0.01:
                    continue
                add(
                    edge_name,
                    price=edge_entry.price,
                    unit="м",
                    category="Кромка",
                    sku=edge_entry.article,
                    thickness=0.4,
                    metadata={"width_mm": 19},
                )
    return list(items.values())


def _hardware_spec(
    spec: BazisSpec, hardware_counts: dict[str, int], selections: dict[str, Any]
) -> BazisSpec:
    """Заменить непроверенные петли/ручки на структурно подсчитанные комплекты."""
    copy = BazisSpec(
        project=deepcopy(spec.project),
        products=deepcopy(spec.products),
        warnings=list(spec.warnings),
    )
    labels = {"hinges": "BAZIS: петли (комплект)", "handles": "BAZIS: ручки (комплект)"}
    for product in copy.products:
        remaining = []
        for row in product.get("extra_materials", []):
            name = str(row.get("name") or "").casefold()
            if any(word in name for word in ("петл", "ручк")):
                continue  # заменяем на структурно проверенный комплект
            remaining.append(row)
        for role, label in labels.items():
            count = int(hardware_counts.get(role) or 0)
            if count <= 0 or selections[role].entry is None:
                continue
            remaining.append(
                {
                    "name": label,
                    "code": None,
                    "quantity": count,
                    "unit": "шт",
                    "price": None,
                    "object_count": count,
                    "purchase_verified": True,
                    "quantity_basis": "structurally_complete_sets",
                }
            )
        product["extra_materials"] = remaining
        # Размер кромки из кода материала (K04x19) — номинальный, не из API.
        # Помечаем источник, чтобы отчёт не выдавал его за измеренный.
        for panel in product.get("panels", []):
            for edge in panel.get("edges") or []:
                nominal = edge.get("nominal_from_code") or {}
                if edge.get("width_mm") is None and nominal.get("width_mm") is not None:
                    edge["width_mm"] = nominal["width_mm"]
                    edge["size_source"] = "nominal_code"
                if edge.get("thickness_mm") is None and nominal.get("thickness_mm") is not None:
                    edge["thickness_mm"] = nominal["thickness_mm"]
                    edge["size_source"] = "nominal_code"
    return copy


def _hardware_items(selections: dict[str, Any]) -> list[dict]:
    items = []
    labels = {"hinges": "BAZIS: петли (комплект)", "handles": "BAZIS: ручки (комплект)"}
    for index, (role, label) in enumerate(labels.items(), start=1):
        entry = selections[role].entry
        if entry is None:
            continue
        items.append(
            _item(
                item_id=950000 + index,
                name=label,
                price=entry.price,
                unit="шт",
                category=entry.category or "Фурнитура",
                sku=entry.article,
                thickness=None,
            )
        )
    return items


def tier_estimate(
    spec: BazisSpec,
    *,
    tier_key: str,
    catalog: dict[str, list[dict]] | None = None,
    db_path: str | Path | None = None,
    hardware_counts: dict[str, int] | None = None,
    job_id: str = "kitchen",
    discount_percent: float = 0.0,
    profit_rate: float | None = None,
) -> dict[str, Any]:
    """Закупка + каноническая смета + финансовые блоки одной комплектации."""
    catalog = catalog if catalog is not None else load_catalog(db_path)
    selections = select_tier(catalog, tier_key)
    hardware_counts = hardware_counts or {}

    price_items = _synthetic_items(spec, selections) + _hardware_items(selections)
    priced_spec = _hardware_spec(spec, hardware_counts, selections)
    procurement = build_procurement(priced_spec, price_items, [])

    policy = coerce_policy(None)
    if profit_rate is not None:
        policy = replace(policy, profit_rate=float(profit_rate))
    policy_issues = policy_compliance_issues(policy)
    policy_status = (
        "scenario" if profit_rate is not None and policy_issues
        else "unverified" if policy_issues
        else policy.policy_status
    )
    estimate: Estimate = estimate_from_procurement(
        procurement, job_id=job_id, spec=priced_spec,
        policy_version=policy.version, policy_status=policy_status,
    )

    # Разложить известные строки закупки по компонентам себестоимости.
    components = {
        "material": 0.0,
        "edge": 0.0,
        "facade": 0.0,
        "hardware": 0.0,
        "countertop": 0.0,
    }
    for line in procurement.get("lines") or []:
        amount = float(line.get("amount_rub") or 0)
        category = str(line.get("price_category") or "").casefold()
        if "кромк" in category:
            components["edge"] += amount
        elif "фасад" in category:
            components["facade"] += amount
        elif "столешниц" in category:
            components["countertop"] += amount
        elif "лдсп" in category or "хдф" in category or "дсп" in category:
            components["material"] += amount
        else:
            components["hardware"] += amount

    breakdown = calculate_cost(
        material_cost=components["material"],
        edge_cost=components["edge"],
        facade_cost=components["facade"],
        hardware_cost=components["hardware"],
        countertop_cost=components["countertop"],
        manufacturing_rate=policy.manufacturing_rate,
        installation_rate=policy.installation_rate,
        design_rate=policy.design_rate,
        overhead_rate=policy.overhead_rate,
        profit_rate=policy.profit_rate,
        risk_reserve_rate=policy.risk_reserve_rate,
        tech_director_rate=policy.tech_director_rate,
        manager_rate=policy.manager_rate,
        designer_rate=policy.designer_rate,
        measurement_fee=policy.measurement_fee,
        delivery_fee=policy.delivery_fee,
        delivery_fee_client=policy.delivery_fee_client,
        noncash_markup=policy.noncash_markup,
        min_margin_rate=policy.min_margin_rate,
    )

    known = float(procurement.get("known_purchase_cost_rub") or 0)
    lines_total = sum(float(line.get("amount_rub") or 0) for line in procurement.get("lines") or [])
    missing = list(procurement.get("missing") or [])
    complete = not missing and bool(procurement.get("complete"))
    geometry_notes: list[str] = []
    facade = selections["facades"].entry
    if facade is not None and facade.thickness_mm is not None and abs(facade.thickness_mm - 16) > 0.01:
        geometry_notes.append(
            f"фасад {facade.thickness_mm:g} мм вместо 16 мм: в CAD-деталировке "
            "глубина/петли не перестроены, требуется проверка технолога"
        )
    if any(
        (edge.get("size_source") == "nominal_code")
        for product in priced_spec.products
        for panel in product.get("panels", [])
        for edge in panel.get("edges") or []
    ):
        geometry_notes.append(
            "часть кромки оценена по номинальному размеру из кода K04x19, "
            "а не по измеренной ширине/толщине"
        )
    return {
        "tier": tier_key,
        "name": TIER_BY_KEY[tier_key][0],
        "selections": {
            role: {
                "compatibility": selection.compatibility,
                "name": selection.entry.name if selection.entry else None,
                "article": selection.entry.article if selection.entry else None,
                "unit_price": selection.entry.price if selection.entry else None,
                "unit": selection.entry.unit if selection.entry else None,
            }
            for role, selection in selections.items()
        },
        "procurement": procurement,
        "estimate": estimate,
        "components": components,
        "financial": {
            "purchase_known": breakdown.cost_price,
            "manufacturing": breakdown.manufacturing,
            "installation": breakdown.installation,
            "design": breakdown.design,
            "overhead": breakdown.overhead,
            "subtotal": breakdown.subtotal,
            "profit": breakdown.profit,
            "salaries": breakdown.tech_director + breakdown.manager_salary + breakdown.designer_salary,
            "furniture_cash": breakdown.furniture_cash,
            "delivery_client": breakdown.delivery_client,
            "final_cash": breakdown.final_cash,
            "final_noncash": breakdown.final_noncash,
        },
        "policy": {"version": policy.version, "status": policy_status,
                   "profit_rate": policy.profit_rate,
                   "installation_rate": policy.installation_rate,
                   "fingerprint": policy_fingerprint(policy),
                   "compliance_issues": policy_issues},
        "diagnostic_only": True,
        "missing": missing,
        "lines_total": round(lines_total, 2),
        "lines_match_subtotal": abs(lines_total - known) <= 0.05,
        "complete": complete,
        "geometry_notes": geometry_notes,
        "blocking": "закупка неполная: итог не является полной стоимостью" if not complete else "",
    }
