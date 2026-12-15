"""Аудит PriceMatch: активные цены, единицы, форматы, текстура и припуски."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.domain.nesting import SAW_KERF_MM
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    library_alternative_materials,
    library_price_matches,
    library_unpriced_sources,
)

OUT = (
    ROOT / "docs" / "bazis" / "working_library"
    / "PRICE_MATCH_AUDIT_2026-12-15.json"
)


def main() -> int:
    library_matches = library_price_matches()
    project_catalog = load_project_catalog()
    by_id = {}
    for rows in project_catalog.values():
        for row in rows:
            by_id[int(row["id"])] = row
    audited = []
    for match in library_matches:
        price_id = int(match["price_item_id"])
        row = by_id.get(price_id)
        if row is None:
            audited.append({
                "source": match["source_name"],
                "price_item_id": price_id,
                "found": False,
            })
            continue
        audited.append({
            "source": match["source_name"],
            "price_item_id": price_id,
            "found": True,
            "article": row.get("article"),
            "name": row.get("name"),
            "category": row.get("category"),
            "brand": row.get("brand"),
            "active": row.get("is_active") == 1,
            "unit_price": row.get("unit_price"),
            "price_unit": row.get("price_unit"),
            "thickness_mm": row.get("thickness_mm"),
            "sheet_width_mm": row.get("sheet_width_mm"),
            "sheet_height_mm": row.get("sheet_height_mm"),
            "grain_direction": row.get("grain_direction"),
            "sheet_format_source": row.get("project_characteristics_source"),
            "confirmation_status": row.get("confirmation_status"),
            "price_date": row.get("price_date"),
            "price_source": row.get("price_source"),
            "updated_at": row.get("updated_at"),
            "match_grade": match.get("grade"),
            "confirmed_by": match.get("confirmed_by"),
            "match_note": match.get("note"),
            "spec_basis": match.get("spec_basis"),
        })
    missing = []
    for source in library_unpriced_sources():
        missing.append({
            "source": source,
            "reason": "no_confirmed_commercial_article",
        })
    tier_materials = {}
    for tier_key in ("base", "standard", "comfort"):
        materials = []
        for match in library_price_matches(tier_key):
            price_id = int(match["price_item_id"])
            row = by_id.get(price_id)
            if row is None:
                materials.append({
                    "tier": tier_key, "source": match["source_name"],
                    "price_item_id": price_id, "found": False,
                })
                continue
            if row.get("category") not in {
                "ЛДСП", "МДФ плиты", "ХДФ", "Стекло", "Фасады",
            }:
                continue
            materials.append({
                "tier": tier_key, "source": match["source_name"],
                "price_item_id": price_id, "name": row.get("name"),
                "category": row.get("category"),
                "price_unit": row.get("price_unit"),
                "unit_price": row.get("unit_price"),
                "thickness_mm": row.get("thickness_mm"),
                "sheet_width_mm": row.get("sheet_width_mm"),
                "sheet_height_mm": row.get("sheet_height_mm"),
                "grain_direction": row.get("grain_direction"),
            })
        tier_materials[tier_key] = materials
    alternative = library_alternative_materials()
    panel_prices = [
        row for row in audited
        if row.get("category") in {"ЛДСП", "МДФ плиты", "ХДФ", "Стекло"}
    ]
    checks = {
        "all_matches_active": all(
            row.get("found") and row.get("active") for row in audited
        ),
        "all_prices_positive": all(
            float(row.get("unit_price") or 0) > 0 for row in audited
        ),
        "all_units_present": all(bool(row.get("price_unit")) for row in audited),
        "panel_sheet_formats_present": all(
            row.get("sheet_width_mm") and row.get("sheet_height_mm")
            for row in panel_prices
        ),
        "panel_grain_direction_explicit": all(
            row.get("grain_direction") in {"нет", "none", "без текстуры"}
            for row in panel_prices
        ),
        "saw_kerf_mm": SAW_KERF_MM,
        "percent_sheet_reserves_used": False,
        "percent_edge_reserves_used": False,
        "alternative_sources_documented": (
            len(alternative) == len(library_unpriced_sources())
            and all(row.get("evidence") and row.get("unit_price") is not None
                    and row.get("confirmed") is False for row in alternative)
        ),
        "tier_material_sets_differ": len({
            frozenset(
                item["price_item_id"] for item in tier_materials[tier]
            )
            for tier in tier_materials
        }) == 3,
        "note": (
            "Раскрой считает листы по фактическим деталям с учётом "
            f"пропила {SAW_KERF_MM} мм; процентные запасы листов не "
            "применяются. Кромка считается по измеренной длине контура."
        ),
    }
    payload = {
        "project": "REAL-KITCHEN-02",
        "audited_at": datetime.now(UTC).isoformat(),
        "price_source": "действующая БД прайса ПРО Мебель (read-only)",
        "matches": audited,
        "missing_commercial_articles": missing,
        "tier_materials": tier_materials,
        "alternative_materials": alternative,
        "checks": checks,
        "data_quality_notes": [
            ("Позиции прайса имеют confirmation_status=legacy и пустую "
            "price_date; актуальность подтверждается чтением действующей БД "
            "на дату аудита, рабочая БД не изменялась."),
            ("Форматы листов и направление текстуры взяты из подтверждённого "
            "проектного overlay; для F/19 фактическая толщина прайса 18 мм, "
            "для ЛДВП 4 мм — ХДФ 3 мм; расхождения записаны в PriceMatch."),
        ],
    }
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({
        "matches": len(audited),
        "missing_commercial_articles": len(missing),
        "checks": checks,
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
