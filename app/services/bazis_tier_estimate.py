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

from app.config import settings
from app.domain.estimate import Estimate
from app.services.bazis_estimate_bridge import estimate_from_procurement
from app.services.bazis_procurement import build_procurement
from app.services.bazis_spec import BazisSpec
from app.services.cost_calc import DiscountInfo
from app.services.financial_policy import policy_compliance_issues, policy_fingerprint
from app.services.order_calc import OrderProduct, calculate_order
from app.services.pricing_policy import coerce_policy, load_policy_from_sqlite
from app.services.variant_catalog import (
    CatalogEntry,
    Requirements,
    Rule,
    load_catalog,
    parse_edge_size,
    select_entry,
)
from app.services.variant_tiers import TIER_BY_KEY


def panel_role(
    material: str, thickness_mm: float | None = None, name: str = ""
) -> str | None:
    """Роль панели по материалу/имени/толщине (не по цене).

    Без толщины сохраняется прежнее эвристическое распознавание по одному
    материалу. С толщиной «Цвета» из PRO100 разбираются как ЛДСП 15–17 мм,
    фасады ≥18 мм, а тонкие цветные элементы не притворяются корпусом.
    """
    text = str(material or "").casefold()
    folded_name = str(name or "").casefold()
    if "стекл" in text or "gls/" in text:
        return "glass"
    if thickness_mm is not None:
        thickness = float(thickness_mm)
        if "профиль" in folded_name or folded_name.strip().startswith("80.g"):
            return None
        if "задняя" in folded_name or folded_name.strip() == "двп" or "двп" in folded_name:
            return "hdf"
        if ("фасад" in folded_name or folded_name.strip() == "мдф") and thickness >= 18:
            return "facades"
        if "фасад" in text:
            return "facades"
        if "цвета" in text:
            if thickness >= 18:
                return "facades"
            if 15 <= thickness <= 17:
                return "ldsp"
            return None
        if any(token in text for token in ("лдсп", "ldsp", "kronospan", "egger")) \
                and 15 <= thickness <= 17:
            return "ldsp"
        if "столешниц" in text or "искусственный камень" in text:
            return "countertop"
        if "хдф" in text or "hdf" in text or "двп" in text:
            return "hdf"
        if "фасад" in text and thickness >= 18:
            return "facades"
        if "мдф" in text and thickness >= 18:
            return "facades"
        return None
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
        corpus_thickness_mm=16.0, facade_thickness_mm=facade_thickness_mm,
        require_known_corpus_thickness=True,
    )
    return {
        role: select_entry(
            catalog.get(role, []), role, rules.get(role) or Rule(), requirements
        )
        for role in ("ldsp", "facades", "edge", "hinges", "drawers", "handles")
    }


def _catalog_item(entry: CatalogEntry, role: str) -> dict:
    """Позиция прайса как есть: реальный ID, артикул, характеристики, цена.

    Никаких синтетических ID и переписанных толщин: если характеристика
    позиции не совпала с CAD-панелью, позиция не подставляется, а панель
    уходит в неподтверждённые с причиной.
    """
    sheet = entry.sheet_format_mm
    edge_thickness, edge_width = entry.edge_size_mm
    metadata = dict(entry.metadata or {})
    return {
        "id": entry.id,
        "internal_id": entry.internal_id or f"ID-{entry.id}",
        "sku": entry.sku or None,
        "manufacturer_sku": entry.manufacturer_sku or None,
        "supplier_sku": entry.supplier_sku or None,
        "name": entry.name,
        "category": entry.category,
        "brand": entry.brand or None,
        "unit_price": entry.price,
        "price_unit": entry.unit,
        "purchase_unit": entry.purchase_unit or entry.unit,
        "calculation_unit": entry.calculation_unit or entry.unit,
        "unit_conversion": entry.unit_conversion if entry.unit_conversion is not None else 1,
        "thickness_mm": entry.thickness_mm if entry.thickness_mm is not None else edge_thickness,
        "sheet_width_mm": sheet[0] if sheet else None,
        "sheet_height_mm": sheet[1] if sheet else None,
        "grain_direction": entry.grain_direction,
        "metadata_json": metadata,
        "price_source": entry.price_source or "price_catalog",
        "price_date": entry.price_date or None,
        "updated_at": entry.updated_at or None,
        "confirmation_status": entry.confirmation_status or "legacy",
        "is_active": entry.is_active,
        "requires_manual_price": entry.requires_manual_price,
        "article": entry.article,
        "article_status": entry.article_status,
        "edge_width_mm": edge_width,
        "edge_thickness_mm": edge_thickness,
        "source_role": role,
    }


def _row_item(row: dict, role: str) -> dict:
    """Позиция прайса из `load_catalog` (dict) в том же виде, что `CatalogEntry`."""
    sheet = row.get("sheet_format_mm")
    edge = row.get("edge_size_mm") or (None, None)
    if role == "edge" and (edge[0] is None or edge[1] is None):
        parsed_edge = parse_edge_size(str(row.get("name") or ""))
        edge = (
            edge[0] if edge[0] is not None else parsed_edge[0],
            edge[1] if edge[1] is not None else parsed_edge[1],
        )
    return {
        **row,
        "id": int(row.get("id") or 0),
        "internal_id": row.get("internal_id") or f"ID-{row.get('id')}",
        "sku": row.get("sku") or None,
        "manufacturer_sku": row.get("manufacturer_sku") or None,
        "supplier_sku": row.get("supplier_sku"),
        "unit_price": row.get("unit_price") if row.get("unit_price") is not None else row.get("price"),
        "price_unit": row.get("price_unit") or row.get("unit"),
        "purchase_unit": row.get("purchase_unit") or row.get("price_unit") or row.get("unit"),
        "calculation_unit": row.get("calculation_unit") or row.get("price_unit") or row.get("unit"),
        "unit_conversion": row.get("unit_conversion", 1),
        "sheet_width_mm": sheet[0] if sheet else row.get("sheet_width_mm"),
        "sheet_height_mm": sheet[1] if sheet else row.get("sheet_height_mm"),
        "grain_direction": row.get("grain_direction"),
        "metadata_json": row.get("metadata_json") or row.get("metadata") or {},
        "price_source": row.get("price_source") or "price_catalog",
        "confirmation_status": row.get("confirmation_status") or "legacy",
        "is_active": row.get("is_active", 1),
        "requires_manual_price": row.get("requires_manual_price", 0),
        "article": row.get("article") or row.get("sku") or row.get("internal_id") or f"ID-{row.get('id')}",
        "edge_width_mm": edge[1] if len(edge) > 1 else row.get("edge_width_mm"),
        "edge_thickness_mm": edge[0] if edge else row.get("edge_thickness_mm"),
        "source_role": role,
    }


def _norm(value: object) -> str:
    return " ".join(str(value or "").casefold().split())


def _find_exact(catalog: dict[str, list[dict]], role: str, material: str) -> dict | None:
    """Точное совпадение имени материала CAD с позицией прайса (без угадывания)."""
    key = _norm(material)
    if not key:
        return None
    for row in catalog.get(role, []):
        if _norm(row.get("name")) == key:
            return row
    return None


def _facade_thickness(spec: BazisSpec) -> float | None:
    """Толщина фасада из CAD: цена фасада подбирается только под неё."""
    values = [
        float(panel.get("thickness_mm"))
        for product in spec.products
        for panel in product.get("panels", [])
        if panel_role(
            str(panel.get("material") or ""),
            panel.get("thickness_mm"),
            str(panel.get("name") or ""),
        ) == "facades"
        and panel.get("thickness_mm") is not None
    ]
    if not values:
        return None
    return max(set(values), key=values.count)


def _edge_code(name: str) -> tuple[float | None, float | None]:
    import re

    match = re.search(r"\bK(\d{2})x(\d+)", str(name or ""), re.IGNORECASE)
    if not match:
        return None, None
    return int(match.group(1)) / 10, float(match.group(2))


def _compat_reason(entry: CatalogEntry | None, role: str, thickness: float | None) -> str | None:
    """Причина, по которой позиция прайса не заменяет CAD-материал."""
    if entry is None:
        return "no_tier_material"
    thickness_entry = entry.thickness_mm
    if thickness_entry is None and role == "edge":
        thickness_entry = entry.edge_size_mm[0]
    if role in ("ldsp", "facades"):
        if thickness is None:
            return "cad_thickness_missing"
        if thickness_entry is None:
            return "selected_thickness_missing"
        if thickness_entry is not None and abs(float(thickness_entry) - float(thickness)) > 0.01:
            return "panel_thickness_incompatible"
    if role == "ldsp" and entry.unit != "лист":
        return "ldsp_unit_not_sheet"
    if role == "facades" and entry.unit != "м²":
        return "facade_unit_not_m2"
    return None


def _row_compat_reason(row: dict, role: str, thickness: float | None) -> str | None:
    if thickness is None:
        return "cad_thickness_missing"
    thickness_row = row.get("thickness_mm")
    if thickness_row is None and role == "edge":
        edge = row.get("edge_size_mm") or (None, None)
        thickness_row = edge[0]
    if role in ("ldsp", "facades"):
        if thickness_row is None:
            return "selected_thickness_missing"
        if thickness_row is not None and abs(float(thickness_row) - float(thickness)) > 0.01:
            return "panel_thickness_incompatible"
    if role == "ldsp" and (row.get("price_unit") or row.get("unit")) != "лист":
        return "ldsp_unit_not_sheet"
    if role == "facades" and (row.get("price_unit") or row.get("unit")) != "м²":
        return "facade_unit_not_m2"
    return None


def _merge_missing(primary: list[dict], explicit: list[dict]) -> list[dict]:
    """Объединить missing без дублей; явная причина материала важнее общей."""
    merged: list[dict] = []
    index: dict[tuple, int] = {}
    for row in list(explicit) + list(primary):
        key = (str(row.get("source") or ""), tuple(str(ref) for ref in row.get("source_refs") or []))
        if key in index:
            if row.get("category") == "material_incompatible":
                merged[index[key]] = row
            continue
        index[key] = len(merged)
        merged.append(row)
    return merged


def _assign_panels(
    spec: BazisSpec,
    selections: dict[str, Any],
    catalog: dict[str, list[dict]],
    matches: list[dict] | None = None,
) -> tuple[BazisSpec, list[dict], list[dict], list[dict]]:
    """Подставить реальные позиции прайса, не подменяя характеристики.

    Возвращает (спецификация с именами реальных позиций, позиции прайса,
    назначения материалов, явные замечания о несовместимости).
    """
    copy = BazisSpec(
        project=deepcopy(spec.project),
        products=deepcopy(spec.products),
        warnings=list(spec.warnings),
    )
    items: dict[int, dict] = {}
    assignments: list[dict] = []
    issues: list[dict] = []
    rows_by_id: dict[int, tuple[str, dict]] = {}
    for catalog_role, rows in (catalog or {}).items():
        for row in rows or []:
            try:
                item_id = int(row.get("id"))
            except (TypeError, ValueError):
                continue
            rows_by_id.setdefault(item_id, (catalog_role, row))

    def confirmed_match(source: str, role: str) -> tuple[dict | None, dict | None]:
        """Подтверждённое PriceMatch соответствие source -> позиция прайса.

        Сопоставление не обязано совпадать буквально: источник — название
        PRO100/книги, цель — позиция действующего прайса. Роль фиксируется в
        ``source_category``, чтобы один дизайнерский материал не смешивал
        ЛДСП 16 мм и фасад 19 мм.
        """
        key = _norm(source)
        if not key or not matches:
            return None, None
        for match in matches:
            if (str(match.get("grade") or "") != "confirmed"
                    or not match.get("confirmed_by")):
                continue
            if _norm(match.get("source_name")) != key:
                continue
            category = _norm(match.get("source_category"))
            if category and not (
                category == role
                or category.startswith((role + ":", role + "/"))
            ):
                continue
            try:
                price_id = int(match.get("price_item_id"))
            except (TypeError, ValueError):
                continue
            row_with_role = rows_by_id.get(price_id)
            if row_with_role is None:
                continue
            _, row = row_with_role
            return row, match
        return None, None

    def frozen_row(role: str, item_id, article) -> dict | None:
        """Позиция из замороженного каталога по уже принятому решению."""
        for row in catalog.get(role, []):
            if item_id is not None and int(row.get("id") or 0) == int(item_id):
                return row
        if article:
            matches = [
                row for row in catalog.get(role, [])
                if str(row.get("article") or row.get("sku") or "") == str(article)
            ]
            if len(matches) == 1:
                return matches[0]
        return None

    def add(entry: CatalogEntry, role: str) -> dict:
        item = _catalog_item(entry, role)
        items[item["id"]] = item
        return item

    def issue(source: str, reason: str, ref: str, **extra) -> None:
        from app.services.bazis_procurement import missing_category

        issues.append({
            "source": source, "reason": reason,
            "category": missing_category(reason),
            "source_refs": [ref], "amount_rub": None, **extra,
        })

    for product in copy.products:
        for panel in product.get("panels", []):
            original = str(panel.get("material") or "")
            role = panel_role(
                original, panel.get("thickness_mm"),
                str(panel.get("name") or ""),
            )
            ref = str(
                panel.get("source_path") or panel.get("source_index")
                or panel.get("name") or ""
            )
            thickness = panel.get("thickness_mm")
            if role is None:
                issue(original, "material_identity_missing", ref)
                panel["price_unmapped"] = True
                continue
            spec_basis = "original"
            chosen: dict | None = None
            source_kind = ""
            variant_material = panel.get("variant_material")
            if (role in ("ldsp", "facades")
                    and isinstance(variant_material, dict)
                    and variant_material.get("item_id") is not None):
                # Это решение уже зафиксировано конструкцией/снимком.
                # Повторно select_entry здесь не вызывается.
                row = frozen_row(
                    role, variant_material.get("item_id"),
                    variant_material.get("article"),
                )
                if row is not None and _row_compat_reason(
                    row, role, thickness
                ) is None:
                    chosen = _row_item(row, role)
                    items[chosen["id"]] = chosen
                    source_kind = "frozen_variant"
                else:
                    issue(
                        original,
                        "frozen_variant_item_missing"
                        if row is None else _row_compat_reason(row, role, thickness)
                        or "panel_thickness_incompatible",
                        ref,
                        cad_thickness_mm=thickness,
                        selected_article=variant_material.get("article"),
                        selected_thickness_mm=(
                            row.get("thickness_mm") if row else None
                        ),
                    )
            elif role in ("ldsp", "facades"):
                exact = _find_exact(catalog, role, original)
                matched_row, match = confirmed_match(original, role)
                if matched_row is not None:
                    matched = _row_item(matched_row, role)
                    if matched.get("price_unit") not in ("лист", "м²"):
                        issue(
                            original, "incompatible_price_unit", ref,
                            selected_article=matched.get("article"),
                            selected_unit=matched.get("price_unit"),
                        )
                    else:
                        chosen = matched
                        items[chosen["id"]] = chosen
                        source_kind = "price_match"
                        match = match or {}
                        spec_basis = str(match.get("spec_basis") or "original")
                        assignments_note = {
                            "design_material": original,
                            "constructive_material": chosen["name"],
                            "design_thickness_mm": thickness,
                            "price_thickness_mm": chosen.get("thickness_mm"),
                            "match_note": match.get("note"),
                            "match_source": "price_matches",
                            "spec_basis": spec_basis,
                        }
                        if (
                            thickness is not None
                            and chosen.get("thickness_mm") is not None
                            and abs(float(chosen["thickness_mm"]) - float(thickness)) > 0.01
                        ):
                            assignments_note["characteristic_note"] = (
                                "толщина PRO100 и прайса различается; "
                                "соответствие подтверждено PriceMatch"
                            )
                elif exact is not None and _row_compat_reason(exact, role, thickness) is None:
                    chosen = _row_item(exact, role)
                    items[chosen["id"]] = chosen
                    source_kind = "cad_material_exact"
                else:
                    selection = selections.get(role)
                    entry = selection.entry if selection else None
                    reason = _compat_reason(entry, role, thickness)
                    if entry is not None and reason is None:
                        chosen = add(entry, role)
                        source_kind = "tier_material"
                    else:
                        has_same_role = bool(catalog.get(role))
                        if entry is None and has_same_role:
                            reason = "no_compatible_tier_material"
                        issue(
                            original, reason or "no_tier_material", ref,
                            cad_thickness_mm=thickness,
                            selected_material=entry.name if entry else None,
                            selected_thickness_mm=entry.thickness_mm if entry else None,
                            selected_article=entry.article if entry else None,
                        )
            else:
                # Столешница/ХДФ: только точное совпадение с прайсом и та же
                # единица; иначе правило пересчёта не подтверждено.
                exact = _find_exact(catalog, role, original)
                matched_row, match = confirmed_match(original, role)
                if matched_row is not None:
                    matched = _row_item(matched_row, role)
                    if matched.get("price_unit") not in ("лист", "м²"):
                        issue(
                            original, "incompatible_price_unit", ref,
                            selected_article=matched.get("article"),
                            selected_unit=matched.get("price_unit"),
                        )
                    else:
                        chosen = matched
                        items[chosen["id"]] = chosen
                        source_kind = "price_match"
                        match = match or {}
                        spec_basis = str(match.get("spec_basis") or "original")
                        assignments_note = {
                            "design_material": original,
                            "constructive_material": chosen["name"],
                            "design_thickness_mm": thickness,
                            "price_thickness_mm": chosen.get("thickness_mm"),
                            "match_note": match.get("note"),
                            "match_source": "price_matches",
                            "spec_basis": spec_basis,
                        }
                elif exact is None:
                    issue(original, "price_exists_unmapped" if any(
                        _norm(original) in _norm(row.get("name"))
                        for row in catalog.get(role, [])
                    ) else "no_exact_price_match", ref)
                else:
                    chosen = _row_item(exact, role)
                    items[chosen["id"]] = chosen
                    source_kind = "cad_material_exact"
            if chosen is not None:
                panel["cad_material"] = original
                panel["material"] = chosen["name"]
                panel["material_source"] = source_kind
                panel["price_item_id"] = chosen["id"]
                panel["price_article"] = chosen.get("article")
                panel["spec_basis"] = spec_basis
                assignment_row = {
                    "kind": "panel", "source": original, "role": role,
                    "source_ref": ref, "assignment": source_kind,
                    "price_item_id": chosen["id"], "article": chosen.get("article"),
                    "name": chosen["name"], "thickness_mm": chosen.get("thickness_mm"),
                    "unit": chosen.get("price_unit"),
                    "spec_basis": spec_basis,
                }
                if source_kind == "price_match":
                    assignment_row.update(assignments_note)
                assignments.append(assignment_row)
            else:
                panel["price_unmapped"] = True

            for edge in panel.get("edges") or []:
                edge_name = str(edge.get("name") or "")
                if not edge_name:
                    continue
                edge_ref = f"{ref}:edge:{edge.get('side')}"
                width = edge.get("width_mm")
                thickness_e = edge.get("thickness_mm")
                nominal = edge.get("nominal_from_code") or {}
                if width is None:
                    width = nominal.get("width_mm")
                if thickness_e is None:
                    thickness_e = nominal.get("thickness_mm")
                if width is None or thickness_e is None:
                    parsed_thickness, parsed_width = _edge_code(edge_name)
                    width = width if width is not None else parsed_width
                    thickness_e = thickness_e if thickness_e is not None else parsed_thickness
                measured_size = (
                    edge.get("width_mm") is not None
                    and edge.get("thickness_mm") is not None
                )
                edge_selection = selections.get("edge")
                entry = edge_selection.entry if edge_selection else None
                variant_edge = edge.get("variant_edge")
                if isinstance(variant_edge, dict) and variant_edge.get("status"):
                    status = variant_edge.get("status")
                    if status not in ("tier_article", "compatible_article"):
                        issue(
                            edge_name, "edge_dimensions_unverified", edge_ref,
                            cad_width_mm=width, cad_thickness_mm=thickness_e,
                            selected_material=variant_edge.get("name"),
                            selected_width_mm=variant_edge.get("width_mm"),
                            selected_thickness_mm=variant_edge.get("thickness_mm"),
                            selected_article=variant_edge.get("article"),
                            note=variant_edge.get("note"),
                        )
                        continue
                    row = frozen_row(
                        "edge", variant_edge.get("item_id"),
                        variant_edge.get("article"),
                    )
                    if row is None:
                        issue(
                            edge_name, "frozen_variant_item_missing", edge_ref,
                            selected_article=variant_edge.get("article"),
                        )
                        continue
                    item = _row_item(row, "edge")
                    items[item["id"]] = item
                    edge["cad_material"] = edge_name
                    edge["name"] = item["name"]
                    edge["price_item_id"] = item["id"]
                    edge["stock_width_mm"] = variant_edge.get("width_mm")
                    if edge.get("width_mm") is None:
                        edge["width_mm"] = variant_edge.get("width_mm")
                    if edge.get("thickness_mm") is None:
                        edge["thickness_mm"] = variant_edge.get("thickness_mm")
                    edge["size_source"] = "variant_construction"
                    assignments.append({
                        "kind": "edge", "source": edge_name, "role": "edge",
                        "source_ref": edge_ref, "assignment": "frozen_variant",
                        "price_item_id": item["id"],
                        "article": item.get("article"),
                        "name": item["name"],
                        "width_mm": variant_edge.get("width_mm"),
                        "thickness_mm": variant_edge.get("thickness_mm"),
                        "unit": item.get("price_unit"),
                    })
                    continue
                matched_edge_row, edge_match = confirmed_match(edge_name, "edge")
                if matched_edge_row is not None:
                    item = _row_item(matched_edge_row, "edge")
                    item_thickness = item.get("edge_thickness_mm")
                    item_width = item.get("edge_width_mm")
                    if item_thickness is None:
                        item_thickness = item.get("thickness_mm")
                    if (
                        item.get("price_unit") != "м"
                        or width is None or thickness_e is None
                        or item_width is None or item_thickness is None
                        or abs(float(width) - float(item_width)) > 0.01
                        or abs(float(thickness_e) - float(item_thickness)) > 0.01
                    ):
                        issue(
                            edge_name, "edge_dimensions_unverified", edge_ref,
                            cad_width_mm=width, cad_thickness_mm=thickness_e,
                            selected_material=item.get("name"),
                            selected_width_mm=item_width,
                            selected_thickness_mm=item_thickness,
                            selected_article=item.get("article"),
                        )
                        continue
                    items[item["id"]] = item
                    edge["cad_material"] = edge_name
                    edge["name"] = item["name"]
                    edge["price_item_id"] = item["id"]
                    edge["stock_width_mm"] = item_width
                    if edge.get("width_mm") is None:
                        edge["width_mm"] = width
                    if edge.get("thickness_mm") is None:
                        edge["thickness_mm"] = thickness_e
                    edge["size_source"] = "price_match"
                    edge_spec_basis = str(
                        (edge_match or {}).get("spec_basis") or "original"
                    )
                    edge["spec_basis"] = edge_spec_basis
                    assignments.append({
                        "kind": "edge", "source": edge_name, "role": "edge",
                        "source_ref": edge_ref, "assignment": "price_match",
                        "price_item_id": item["id"],
                        "article": item.get("article"),
                        "name": item["name"], "width_mm": item_width,
                        "thickness_mm": item_thickness,
                        "unit": item.get("price_unit"),
                        "match_note": (edge_match or {}).get("note"),
                        "match_source": "price_matches",
                        "spec_basis": edge_spec_basis,
                    })
                    continue
                if entry is None:
                    issue(edge_name, "no_tier_material", edge_ref)
                    continue
                entry_thickness, entry_width = entry.edge_size_mm
                if entry_thickness is None:
                    entry_thickness = entry.thickness_mm
                if (width is None or thickness_e is None
                        or entry_width is None or entry_thickness is None
                        or abs(float(width) - float(entry_width)) > 0.01
                        or abs(float(thickness_e) - float(entry_thickness)) > 0.01):
                    issue(
                        edge_name, "edge_dimensions_unverified", edge_ref,
                        cad_width_mm=width, cad_thickness_mm=thickness_e,
                        selected_material=entry.name,
                        selected_width_mm=entry_width,
                        selected_thickness_mm=entry_thickness,
                        selected_article=entry.article,
                    )
                    continue
                item = add(entry, "edge")
                edge["cad_material"] = edge_name
                edge["name"] = item["name"]
                edge["price_item_id"] = item["id"]
                edge["stock_width_mm"] = entry_width
                # Номинальный размер из кода материала записываем в саму
                # кромку с пометкой источника: иначе procurement увидит
                # пустую ширину и отбросит корректно сопоставленную кромку.
                if edge.get("width_mm") is None:
                    edge["width_mm"] = width
                if edge.get("thickness_mm") is None:
                    edge["thickness_mm"] = thickness_e
                edge["size_source"] = "measured" if measured_size else "nominal_code"
                assignments.append({
                    "kind": "edge", "source": edge_name, "role": "edge",
                    "source_ref": edge_ref, "assignment": "tier_material",
                    "price_item_id": item["id"], "article": item.get("article"),
                    "name": item["name"], "width_mm": entry_width,
                    "thickness_mm": entry_thickness, "unit": item.get("price_unit"),
                })
    return copy, list(items.values()), assignments, issues


def _hardware_spec(
    spec: BazisSpec, hardware_counts: dict[str, int], selections: dict[str, Any]
) -> tuple[BazisSpec, list[dict], list[dict]]:
    """Структурные комплекты петель/ручек — реальными позициями прайса.

    Количество по-прежнему структурное (чашка = петля, тело ручки = ручка) и
    не подтверждено технологом, поэтому строка помечается
    `quantity_status="unverified"`, а не выдаётся за проверенную закупку.
    """
    copy = BazisSpec(
        project=deepcopy(spec.project),
        products=deepcopy(spec.products),
        warnings=list(spec.warnings),
    )
    items: dict[int, dict] = {}
    assignments: list[dict] = []
    for product in copy.products:
        remaining = []
        for row in product.get("extra_materials", []):
            name = str(row.get("name") or "").casefold()
            role = (
                "hinges" if "петл" in name
                else "handles" if "ручк" in name and "профиль" not in name
                else None
            )
            if str(row.get("unit") or "").casefold() == "м":
                role = None
            if role is not None:
                count = int(hardware_counts.get(role) or 0)
                entry = selections[role].entry
                # Если новая позиция не выбрана и структурного количества
                # нет, сохраняем исходные строки проекта (например, FIRMAX),
                # чтобы они не исчезли из закупки молча.
                if count > 0 and entry is not None:
                    continue
            remaining.append(row)
        for role in ("hinges", "handles"):
            count = int(hardware_counts.get(role) or 0)
            entry = selections[role].entry
            if count <= 0 or entry is None:
                continue
            item = _catalog_item(entry, role)
            items[item["id"]] = item
            remaining.append({
                "name": entry.name,
                "code": item.get("article"),
                "quantity": count,
                "unit": "шт",
                "price": entry.price,
                "object_count": count,
                "purchase_verified": True,
                "quantity_verified": False,
                "quantity_status": "unverified",
                "quantity_basis": "structural_complete_sets",
                "price_item_id": entry.id,
                "cad_source": role,
            })
            assignments.append({
                "kind": "hardware", "source": role, "role": role,
                "source_ref": "structural", "assignment": "tier_material",
                "price_item_id": entry.id, "article": item.get("article"),
                "name": item["name"], "quantity": count,
                "quantity_status": "unverified", "unit": "шт",
            })
        product["extra_materials"] = remaining
    return copy, list(items.values()), assignments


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
    selections: dict[str, Any] | None = None,
    policy: Any | None = None,
    extra_items: list[dict] | None = None,
    matches: list[dict] | None = None,
    verified_library: bool = False,
) -> dict[str, Any]:
    """Закупка + каноническая смета + финансовые блоки одной комплектации."""
    catalog = catalog if catalog is not None else load_catalog(db_path)
    facade_thickness = _facade_thickness(spec)
    # Если выбор уже зафиксирован снимком — не подбираем материалы заново.
    if selections is None:
        selections = select_tier(
            catalog, tier_key, facade_thickness_mm=facade_thickness
        )
    hardware_counts = hardware_counts or {}

    priced_spec, panel_items, panel_assignments, material_issues = _assign_panels(
        spec, selections, catalog, matches=matches
    )
    priced_spec, hardware_items, hardware_assignments = _hardware_spec(
        priced_spec, hardware_counts, selections
    )
    # Целевые позиции PriceMatch тоже должны попасть в items: иначе
    # build_procurement увидит сопоставление, но не найдёт саму позицию
    # прайса (стекло, крепёж, выбранные замены).
    priced_items = panel_items + hardware_items + list(extra_items or [])
    priced_ids = {
        int(row.get("id")) for row in priced_items
        if row.get("id") is not None
    }
    match_items: list[dict] = []
    for match in matches or []:
        if str(match.get("grade") or "") != "confirmed" or not match.get("confirmed_by"):
            continue
        try:
            price_id = int(match.get("price_item_id"))
        except (TypeError, ValueError):
            continue
        if price_id in priced_ids:
            continue
        for rows in (catalog or {}).values():
            row = next(
                (
                    item for item in rows or []
                    if int(item.get("id") or 0) == price_id
                ),
                None,
            )
            if row is not None:
                match_items.append(deepcopy(row))
                priced_ids.add(price_id)
                break
    drawer_entry = selections["drawers"].entry
    procurement = build_procurement(
        priced_spec,
        priced_items + match_items,
        list(matches or []),
        drawer_candidates=(
            [_catalog_item(drawer_entry, "drawers")] if drawer_entry is not None else []
        ),
        verified_library=verified_library,
    )
    missing = _merge_missing(procurement.get("missing") or [], material_issues)
    procurement["missing"] = missing

    # Финансовая политика: сначала профиль из БД (только чтение), иначе
    # config.py. 35 % — не «рабочая» ставка, а явный альтернативный сценарий:
    # он помечается и блокирует утверждение.
    if policy is None:
        policy = (
            load_policy_from_sqlite(db_path)
            if db_path is not None
            else coerce_policy(None)
        )
    if profit_rate is not None:
        policy = replace(policy, profit_rate=float(profit_rate))
    policy_issues = list(policy_compliance_issues(policy))
    if db_path is not None and policy.source != "db" and settings.is_production:
        policy_issues.append(
            "В производственном режиме нет активной политики в БД: "
            "утверждение КП запрещено"
        )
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
    component_fields = tuple(components)
    components_by_class = {
        key: {field: 0.0 for field in component_fields}
        for key in (
            "confirmed", "assumed_characteristic", "unverified_quantity",
            "alternative",
        )
    }
    for line in procurement.get("lines") or []:
        amount = float(line.get("amount_rub") or 0)
        category = str(line.get("price_category") or "").casefold()
        role = str(line.get("role") or "")
        if role == "edge" or "кромк" in category:
            bucket = "edge"
        elif role == "facades" or "фасад" in category or "эфтри" in category or "пвх" in category:
            bucket = "facade"
        elif role == "countertop" or "столешниц" in category:
            bucket = "countertop"
        elif role in ("ldsp", "hdf") or "лдсп" in category or "хдф" in category or "дсп" in category:
            bucket = "material"
        else:
            bucket = "hardware"
        components[bucket] += amount
        cost_class = str(line.get("cost_class") or "confirmed")
        components_by_class.setdefault(
            cost_class, {field: 0.0 for field in component_fields}
        )[bucket] += amount

    # Заказ из одного изделия через актуальное финансовое ядро: доставка
    # начисляется один раз за рейс, замер и работы — теми же функциями, что
    # у обычной сметы. Совместный раскрой уже выполнен в build_procurement
    # по всему заказу, поэтому повторно деталировку не раскраиваем.
    discount = (
        DiscountInfo(discount_type="percent", discount_value=discount_percent)
        if discount_percent
        else None
    )
    order_product = OrderProduct(
        id=job_id,
        name=TIER_BY_KEY[tier_key][0],
        material_cost=components["material"],
        edge_cost=components["edge"],
        facade_cost=components["facade"],
        hardware_cost=components["hardware"],
        countertop_cost=components["countertop"],
    )
    order = calculate_order(
        [order_product],
        trips=1,
        delivery_per_trip=policy.delivery_fee_client,
        measurement_fee=policy.measurement_fee,
        discount=discount,
        policy=policy,
    )
    breakdown = order.aggregate

    known = float(procurement.get("known_purchase_cost_rub") or 0)
    lines_total = sum(float(line.get("amount_rub") or 0) for line in procurement.get("lines") or [])
    unverified = list(procurement.get("unverified_quantities") or [])
    assumptions = list(procurement.get("assumptions") or [])
    complete = (
        not missing and not unverified and not assumptions
        and bool(procurement.get("complete"))
    )
    client_ready = complete and estimate.can_approve and not policy_issues
    client_blocking = []
    if not complete:
        client_blocking.append(
            "закупка неполная или содержит допущения/неподтверждённые количества"
        )
    if policy_issues:
        client_blocking.extend(policy_issues)
    if not estimate.can_approve:
        client_blocking.extend(issue.code for issue in estimate.blocking_issues)
    client_blocking = list(dict.fromkeys(client_blocking))
    geometry_notes: list[str] = []
    facade = selections["facades"].entry
    if facade_thickness is not None and (
        facade is None or facade.thickness_mm is None
        or abs(facade.thickness_mm - facade_thickness) > 0.01
    ):
        geometry_notes.append(
            f"фасад CAD {facade_thickness:g} мм: в комплектации нет совместимой "
            "позиции — цена не подставлена, толщина не подменялась"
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
        "components_confirmed": components_by_class["confirmed"],
        "components_assumed": components_by_class["assumed_characteristic"],
        "components_unverified_quantity": components_by_class["unverified_quantity"],
        "components_alternative": components_by_class["alternative"],
        "financial": {
            "purchase_known": breakdown.cost_price,
            "purchase_confirmed": float(
                procurement.get("confirmed_purchase_cost_rub") or 0
            ),
            "purchase_assumed": float(
                procurement.get("assumed_characteristic_cost_rub") or 0
            ),
            "purchase_unverified_quantity": float(
                procurement.get("unverified_quantity_cost_rub") or 0
            ),
            "purchase_alternative": float(
                procurement.get("alternative_purchase_cost_rub") or 0
            ),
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
            "delivery_trips": order.trips,
            "delivery_charged_once": order.delivery,
            "measurement": order.measurement,
        },
        "policy": {"version": policy.version, "status": policy_status,
                   "profit_rate": policy.profit_rate,
                   "installation_rate": policy.installation_rate,
                   "source": policy.source,
                   "fingerprint": policy_fingerprint(policy),
                   "compliance_issues": policy_issues},
        "diagnostic_only": True,
        "missing": missing,
        "unverified_quantities": unverified,
        "assumptions": assumptions,
        "assignments": panel_assignments + hardware_assignments,
        "lines_total": round(lines_total, 2),
        "lines_match_subtotal": abs(lines_total - known) <= 0.05,
        "complete": complete,
        "joint_nesting_scope": procurement.get("joint_nesting_scope"),
        "geometry_notes": geometry_notes,
        "client_price": {
            "available": client_ready,
            "status": "available" if client_ready else "blocked",
            "amount_cash": breakdown.final_cash if client_ready else None,
            "amount_noncash": breakdown.final_noncash if client_ready else None,
            "diagnostic_amount_cash": breakdown.final_cash,
            "diagnostic_amount_noncash": breakdown.final_noncash,
            "blocking_reasons": client_blocking,
            "note": (
                "Не цена клиенту: неполная закупка/допущения; "
                "сумма выше — только диагностика."
                if not client_ready else ""
            ),
        },
        "blocking": (
            "закупка неполная: итог не является полной стоимостью"
            if not complete else ""
        ),
    }
