"""Контур A REAL-KITCHEN-02: точная исходная деталировка PRO100.

Здесь нет собственного расчётного ядра и нет подмены материалов:
деталировка читается из обезличенного реестра 168 деталей (снимок
``pro100_details_168.json``), материалы и фурнитура сопоставляются с прайсом
только по точному имени/артикулу. Комплектация ``tier`` не подбирается,
поэтому отсутствующая позиция остаётся в ``missing`` и блокирует цену
клиенту. Финансовые блоки считает существующий ``tier_estimate``.

Незарегистрированные строки исходного ``details.txt`` (8 строк «Стоевая»,
10 единиц) не растворяются в нулях: они возвращаются в
``unregistered_source_rows`` для подтверждения технологом.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
)
from app.services.bazis_spec import BazisSpec
from app.services.bazis_tier_estimate import (
    _row_item,
    panel_role,
    tier_estimate,
)
from app.services.variant_catalog import Selection

ROOT = Path(__file__).resolve().parents[2]
DETAILS_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02" / "pro100_details_168.json"
)
INVENTORY_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02" / "source_inventory.json"
)

CONTOUR = "A"
PROJECT_NAME = "REAL-KITCHEN-02"
EXPECTED_ROWS = 81
EXPECTED_UNITS = 168


def load_detail_registry(path: str | Path | None = None) -> dict:
    """Загрузить и проверить обезличенный реестр 168 деталей PRO100."""
    target = Path(path) if path is not None else DETAILS_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise TypeError("в реестре PRO100 нет списка rows")
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(
            f"реестр PRO100 содержит {len(rows)} строк вместо {EXPECTED_ROWS}"
        )
    units = sum(int(float(row.get("quantity") or 0)) for row in rows)
    if units != EXPECTED_UNITS:
        raise ValueError(
            f"реестр PRO100 содержит {units} деталей вместо {EXPECTED_UNITS}"
        )
    seen: set[str] = set()
    for row in rows:
        row_id = str(row.get("row_id") or "")
        if not row_id or row_id in seen:
            raise ValueError("в реестре PRO100 повтор или пустой row_id")
        seen.add(row_id)
        for key in ("width_mm", "height_mm", "thickness_mm"):
            if float(row.get(key) or 0) <= 0:
                raise ValueError(f"{row_id}: некорректный размер {key}")
        if int(float(row.get("quantity") or 0)) <= 0:
            raise ValueError(f"{row_id}: некорректное количество")
        if not str(row.get("material") or "").strip():
            raise ValueError(f"{row_id}: не указан материал")
    return data


def load_source_hardware(path: str | Path | None = None) -> list[dict]:
    """13 позиций / 174 единицы из PRO100 elements.txt (без КП-добавок)."""
    target = Path(path) if path is not None else INVENTORY_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    items = (data.get("hardware") or {}).get("items") or []
    if not items:
        raise ValueError("в source_inventory.json нет фурнитуры PRO100")
    return [deepcopy(row) for row in items]


def normalize_source_hardware(hardware: list[dict]) -> list[dict]:
    """Свернуть три компонента AVENTOS в один комплект без двойного учёта."""
    normalized: list[dict] = []
    aventos: list[dict] = []
    for row in hardware:
        name = str(row.get("name") or "")
        if name.startswith("Подъемный механизм AVENTOS HK-XS"):
            aventos.append(row)
            continue
        normalized.append(deepcopy(row))
    if aventos:
        kit_name = (
            "AVENTOS HK-XS: комплект (силовой механизм + крепление фасада "
            "+ крепление корпуса)"
        )
        normalized.append({
            "name": kit_name,
            "quantity": 1,
            "unit": "шт",
            "source": "PRO100 elements.txt (3 компонента = 1 комплект)",
            "components": [str(row.get("name")) for row in aventos],
            "source_quantities": [row.get("quantity") for row in aventos],
        })
    return normalized


def detail_role(row: dict) -> str | None:
    """Роль детали по точному материалу, имени и толщине."""
    return panel_role(
        str(row.get("material") or ""),
        row.get("thickness_mm"),
        str(row.get("name") or ""),
    )


def coverage(registry: dict) -> dict:
    """Сводка реестра по ролям и толщинам — без округления количеств."""
    roles: dict[str, dict] = {}
    by_thickness: dict[str, dict] = {}
    for row in registry["rows"]:
        role = detail_role(row) or "unclassified"
        quantity = int(float(row.get("quantity") or 0))
        area = (
            float(row.get("width_mm") or 0)
            * float(row.get("height_mm") or 0)
            * quantity
            / 1_000_000
        )
        bucket = roles.setdefault(role, {"rows": 0, "units": 0, "area_m2": 0.0})
        bucket["rows"] += 1
        bucket["units"] += quantity
        bucket["area_m2"] = round(bucket["area_m2"] + area, 4)
        key = f"{float(row.get('thickness_mm')):g}"
        bucket_t = by_thickness.setdefault(
            key, {"rows": 0, "units": 0, "area_m2": 0.0}
        )
        bucket_t["rows"] += 1
        bucket_t["units"] += quantity
        bucket_t["area_m2"] = round(bucket_t["area_m2"] + area, 4)
    return {
        "roles": roles,
        "by_thickness_mm": by_thickness,
        "rows": len(registry["rows"]),
        "units": sum(int(float(row.get("quantity") or 0)) for row in registry["rows"]),
        "area_m2": round(sum(bucket["area_m2"] for bucket in roles.values()), 4),
    }


def build_source_spec(
    registry: dict | None = None, *, hardware: list[dict] | None = None,
    oversize_ids: set[str] | None = None,
) -> BazisSpec:
    """Спецификация из точной деталировки PRO100 без кромок и замен."""
    registry = registry if registry is not None else load_detail_registry()
    hardware = hardware if hardware is not None else load_source_hardware()
    hardware = normalize_source_hardware(hardware)
    oversize_ids = oversize_ids or set()
    panels = []
    for index, row in enumerate(registry["rows"]):
        role = detail_role(row)
        edges: list[dict] | None
        if role == "ldsp":
            edges = [
                {
                    "side": 1,
                    "name": "Кромка ПВХ 0,8×19 (корпус)",
                    "length_mm": float(row["width_mm"]),
                    "width_mm": 19.0, "thickness_mm": 0.8,
                    "size_source": "geometry_rule_front_edge",
                },
                {
                    "side": 2,
                    "name": "Кромка ПВХ 0,4×19 (корпус)",
                    "length_mm": float(row["height_mm"]),
                    "width_mm": 19.0, "thickness_mm": 0.4,
                    "size_source": "geometry_rule_side_edge",
                },
                {
                    "side": 3,
                    "name": "Кромка ПВХ 0,4×19 (корпус)",
                    "length_mm": float(row["height_mm"]),
                    "width_mm": 19.0, "thickness_mm": 0.4,
                    "size_source": "geometry_rule_side_edge",
                },
            ]
        elif role == "facades":
            edges = [
                {
                    "side": side + 1,
                    "name": "Кромка МДФ 1×22 (фасад)",
                    "length_mm": float(
                        row["width_mm"] if side % 2 == 0 else row["height_mm"]
                    ),
                    "width_mm": 22.0, "thickness_mm": 1.0,
                    "size_source": "geometry_rule_facade_perimeter",
                }
                for side in range(4)
            ]
        elif role == "hdf":
            edges = []
        else:
            edges = None
        panels.append({
            "type": "Панель",
            "name": str(row.get("name") or "").strip()
            or f"Деталь {row.get('row_id')}",
            "code": None,
            "part_code": str(row.get("row_id")),
            "source_path": str(row.get("row_id")),
            "source_index": index,
            "material": str(row.get("material")),
            "length_mm": float(row["width_mm"]),
            "width_mm": float(row["height_mm"]),
            "thickness_mm": float(row["thickness_mm"]),
            "quantity": int(float(row["quantity"])),
            # Кромка рассчитана геометрическим правилом проекта только для
            # подтверждённых ролей; у остальных она не выдумывается.
            "edges": edges,
            "holes": None,
            "contour": None,
            "texture_orientation": None,
            "extra_materials": [],
            "variant_material": None,
            "operations": [],
            "purchase_verified": False,
            "source_line": row.get("source_line"),
            "design_material": str(row.get("material") or ""),
            "price_unmapped": str(row.get("row_id")) in oversize_ids,
        })
    extra_materials = [
        {
            "name": str(row.get("name") or ""),
            "code": None,
            "quantity": float(row.get("quantity") or 0),
            "unit": str(row.get("unit") or "шт"),
            "price": None,
            "object_count": float(row.get("quantity") or 0),
            "purchase_verified": True,
            "quantity_verified": True,
            "quantity_status": "source_elements",
            "quantity_basis": "source_project_elements",
            "source": "PRO100 elements.txt",
        }
        for row in hardware
    ]
    product = {
        "name": f"{PROJECT_NAME} — PRO100 details",
        "article": None,
        "position": None,
        "quantity": 1,
        "panels": panels,
        "other_objects": [],
        "extra_materials": extra_materials,
        "operations": [],
        "object_inventory": [],
        "source": "PRO100 details.txt (реестр 168 деталей)",
    }
    return BazisSpec(
        project={
            "name": PROJECT_NAME,
            "number": "REAL-KITCHEN-02-A",
            "version": "contour-a-1.0",
            "source": "PRO100 details.txt",
            "units": "mm / шт",
        },
        products=[product],
        warnings=[
            "PRO100 «Список деталей» не содержит кромок и привязки к модулям",
        ],
    )


def empty_selections() -> dict[str, Selection]:
    """Запретить подбор комплектации: A считает только точные материалы."""
    return {
        role: Selection(entry=None, compatibility="missing")
        for role in ("ldsp", "facades", "edge", "hinges", "drawers", "handles")
    }


def exact_hardware_items(
    catalog: dict[str, list[dict]], spec: BazisSpec
) -> list[dict]:
    """Позиции прайса, точно совпавшие с фурнитурой PRO100 по имени."""
    names = {
        " ".join(str(row.get("name") or "").casefold().split())
        for product in spec.products
        for row in product.get("extra_materials") or []
    }
    items: list[dict] = []
    seen: set[tuple] = set()
    for role, rows in (catalog or {}).items():
        for row in rows or []:
            key = " ".join(str(row.get("name") or "").casefold().split())
            if key not in names:
                continue
            item = _row_item(row, role)
            identity = (item.get("id"), role, item.get("name"))
            if identity in seen:
                continue
            seen.add(identity)
            items.append(item)
    return items


def estimate_contour_a(
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    registry: dict | None = None,
    hardware: list[dict] | None = None,
    matches: list[dict] | None = None,
    basis: str = "all",
    job_id: str = "real-kitchen-02-a",
) -> dict[str, Any]:
    """Полная смета контура A существующим финансовым ядром.

    Материалы и фурнитура сопоставляются только по точному имени; при
    отсутствии цены строка остаётся в ``missing``, а не заменяется другой
    позицией прайса или комплектацией.
    """
    match_data = build_material_identities(catalog)
    matches = matches if matches is not None else match_data["matches"]
    if basis == "original":
        matches = [
            match for match in matches
            if str(match.get("spec_basis") or "original") == "original"
        ]
    elif basis == "alternative":
        matches = [
            match for match in matches
            if str(match.get("spec_basis") or "original") != "original"
        ]
    registry = registry if registry is not None else load_detail_registry()
    # Деталь больше подтверждённого листа не может быть раскроена: исключаем
    # её из группового раскроя, но фиксируем отдельной строкой missing.
    sheet_by_role_material: dict[tuple[str, str], tuple[float, float]] = {}
    for identity in match_data["identities"]:
        row = None
        if identity.get("price_item_id") is not None:
            for rows in (catalog or {}).values():
                for candidate in rows or []:
                    if int(candidate.get("id") or 0) == int(identity["price_item_id"]):
                        row = candidate
                        break
                if row is not None:
                    break
        if row and row.get("sheet_width_mm") and row.get("sheet_height_mm"):
            sheet_by_role_material[(
                str(identity.get("role") or ""),
                str(identity.get("design_material") or ""),
            )] = (
                float(row["sheet_width_mm"]), float(row["sheet_height_mm"])
            )
    oversize_rows: list[dict] = []
    oversize_ids: set[str] = set()
    for source_row in registry["rows"]:
        role = detail_role(source_row)
        sheet = sheet_by_role_material.get(
            (str(role or ""), str(source_row.get("material") or ""))
        )
        if not sheet:
            continue
        longest = max(float(source_row["width_mm"]), float(source_row["height_mm"]))
        if longest > max(sheet) + 0.01:
            oversize_ids.add(str(source_row.get("row_id")))
            oversize_rows.append({
                "row_id": str(source_row.get("row_id")),
                "material": str(source_row.get("material") or ""),
                "role": role,
                "width_mm": float(source_row["width_mm"]),
                "height_mm": float(source_row["height_mm"]),
                "thickness_mm": float(source_row["thickness_mm"]),
                "quantity": int(float(source_row["quantity"])),
                "sheet_format_mm": list(sheet),
            })
    spec = build_source_spec(
        registry, hardware=hardware, oversize_ids=oversize_ids
    )
    items = exact_hardware_items(catalog, spec)
    # Дополнительные позиции для фурнитуры/комплектов, сопоставленных
    # подтверждённым PriceMatch (source_name остаётся дизайнерским именем).
    matched_items: list[dict] = []
    seen_items: set[tuple] = set()
    matched_ids = {
        int(match.get("price_item_id"))
        for match in matches
        if str(match.get("source_category") or "") not in (
            "ldsp", "facades", "hdf", "edge",
        )
    }
    for role, rows in (catalog or {}).items():
        for row in rows or []:
            if int(row.get("id") or 0) not in matched_ids:
                continue
            item = _row_item(row, role)
            key = (item.get("id"), role)
            if key in seen_items:
                continue
            seen_items.add(key)
            matched_items.append(item)
    items.extend(matched_items)
    row = tier_estimate(
        spec,
        tier_key="base",
        catalog=catalog,
        hardware_counts={},
        job_id=job_id,
        selections=empty_selections(),
        policy=policy,
        extra_items=items,
        matches=matches,
    )
    row["contour"] = CONTOUR
    row["project"] = PROJECT_NAME
    row["name"] = f"{PROJECT_NAME} — контур A (PRO100)"
    row["selection_policy"] = "exact_source_name_only"
    row["source_registry"] = {
        "rows": registry.get("totals", {}).get("rows"),
        "units": registry.get("totals", {}).get("units"),
        "area_m2": registry.get("totals", {}).get("area_m2"),
        "hash": registry.get("source", {}).get("sha256"),
    }
    row["source_coverage"] = coverage(registry)
    row["source_accounting"] = source_accounting(registry, row)
    row["unregistered_source_rows"] = deepcopy(registry.get("extra_rows") or [])
    row["hardware_source"] = "PRO100 elements.txt (13 позиций / 174 единицы)"
    row["hardware_normalization"] = {
        "source_positions": len(hardware) if hardware is not None else len(
            load_source_hardware()
        ),
        "estimate_positions": len(
            spec.products[0].get("extra_materials") or []
        ),
        "aventos_components_merged_into_one_kit": True,
    }
    row["material_identities"] = match_data["summary"]
    row["price_matches_used"] = len(matches)
    row["basis"] = basis
    _annotate_spec_basis(row, matches, match_data["identities"])
    if oversize_rows:
        oversize_missing = [
            {
                "source": item["material"],
                "reason": "sheet_format_too_small",
                "category": "technology_operation",
                "source_refs": [item["row_id"]],
                "amount_rub": None,
                "part_dimensions_mm": [item["width_mm"], item["height_mm"]],
                "sheet_format_mm": item["sheet_format_mm"],
                "note": (
                    "деталь длиннее подтверждённого формата листа; нужен "
                    "другой формат/поставщик или технологическое решение"
                ),
            }
            for item in oversize_rows
        ]
        row["missing"] = list(row.get("missing") or []) + oversize_missing
        (row.setdefault("procurement", {}))["missing"] = row["missing"]
        row["complete"] = False
        client = row.setdefault("client_price", {})
        client["available"] = False
        client["status"] = "blocked"
        client["amount_cash"] = None
        client["amount_noncash"] = None
        blocking = list(client.get("blocking_reasons") or [])
        if "sheet_format_too_small" not in blocking:
            blocking.append("sheet_format_too_small")
        client["blocking_reasons"] = blocking
    row["oversize_panels"] = oversize_rows
    row["source_accounting"] = source_accounting(registry, row)
    return row


def _annotate_spec_basis(
    estimate: dict, matches: list[dict], identities: list[dict]
) -> None:
    """Пометить строки закупки: исходная спецификация PRO100 или замена."""
    basis_by_ref: dict[str, str] = {}
    for assignment in estimate.get("assignments") or []:
        ref = str(assignment.get("source_ref") or "")
        if ref:
            basis_by_ref[ref] = str(
                assignment.get("spec_basis") or "original"
            )
    basis_by_source: dict[str, str] = {}
    for match in matches or []:
        name = str(match.get("source_name") or "").strip().casefold()
        if name:
            basis_by_source[name] = str(
                match.get("spec_basis") or "original"
            )
    for identity in identities or []:
        name = str(identity.get("design_material") or "").strip().casefold()
        if name:
            basis_by_source.setdefault(
                name, str(identity.get("spec_basis") or "original")
            )
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}
    lines = list((estimate.get("procurement") or {}).get("lines") or [])
    for line in lines:
        bases = {
            basis_by_ref.get(str(ref))
            for ref in line.get("source_refs") or []
            if basis_by_ref.get(str(ref))
        }
        if not bases:
            source = str(line.get("source") or "").strip().casefold()
            bases = {basis_by_source.get(source, "original")}
        if len(bases) == 1:
            line_basis = next(iter(bases))
        else:
            line_basis = "mixed"
        line["spec_basis"] = line_basis
        amount = float(line.get("amount_rub") or 0)
        totals[line_basis] = round(totals.get(line_basis, 0.0) + amount, 2)
        counts[line_basis] = counts.get(line_basis, 0) + 1
    estimate["financial_by_spec_basis"] = {
        "purchase_by_basis": totals,
        "lines_by_basis": counts,
        "original_purchase_known": totals.get("original", 0.0),
        "alternative_purchase_known": round(
            sum(value for key, value in totals.items() if key != "original"), 2
        ),
    }


def estimate_contour_a_original(
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    registry: dict | None = None,
    hardware: list[dict] | None = None,
    job_id: str = "real-kitchen-02-a-original",
) -> dict[str, Any]:
    """Исходная спецификация PRO100 без замен толщины/фурнитуры."""
    return estimate_contour_a(
        catalog, policy, registry=registry, hardware=hardware,
        basis="original", job_id=job_id,
    )


def missing_summary(estimate: dict) -> list[dict]:
    """Короткая сводка недостающих цен/характеристик для менеджера."""
    grouped: dict[tuple[str, str, str], dict] = {}
    for item in estimate.get("missing") or []:
        key = (
            str(item.get("source") or ""),
            str(item.get("reason") or ""),
            str(item.get("category") or ""),
        )
        row = grouped.setdefault(key, {
            "source": key[0],
            "reason": key[1],
            "category": key[2],
            "rows": 0,
            "amount_rub": item.get("amount_rub"),
        })
        row["rows"] += 1
    return sorted(
        grouped.values(), key=lambda row: (row["category"], row["source"])
    )


def source_accounting(registry: dict, estimate: dict) -> dict:
    """Учесть каждую единицу реестра: строка закупки или missing."""
    refs: set[str] = set()
    for line in (estimate.get("procurement") or {}).get("lines") or []:
        refs.update(str(ref) for ref in line.get("source_refs") or [])
    for item in estimate.get("missing") or []:
        refs.update(str(ref) for ref in item.get("source_refs") or [])
    accounted_rows = []
    unaccounted_rows = []
    for row in registry["rows"]:
        row_id = str(row.get("row_id"))
        (accounted_rows if row_id in refs else unaccounted_rows).append(row_id)
    accounted_units = sum(
        int(float(row["quantity"])) for row in registry["rows"]
        if str(row.get("row_id")) in refs
    )
    return {
        "rows": len(registry["rows"]),
        "units": sum(int(float(row["quantity"])) for row in registry["rows"]),
        "accounted_rows": len(accounted_rows),
        "accounted_units": accounted_units,
        "unaccounted_rows": unaccounted_rows,
        "complete": not unaccounted_rows,
    }


__all__ = [
    "CONTOUR",
    "DETAILS_PATH",
    "EXPECTED_ROWS",
    "EXPECTED_UNITS",
    "INVENTORY_PATH",
    "build_source_spec",
    "coverage",
    "detail_role",
    "empty_selections",
    "estimate_contour_a",
    "estimate_contour_a_original",
    "exact_hardware_items",
    "load_detail_registry",
    "load_source_hardware",
    "missing_summary",
    "normalize_source_hardware",
    "source_accounting",
]
