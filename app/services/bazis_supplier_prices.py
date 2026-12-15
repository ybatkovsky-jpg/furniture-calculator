"""Локальный overlay подтверждённых цен поставщика.

Не пишет в рабочую БД и не меняет библиотечные оригиналы: цены
подставляются только в переданный каталог для конкретного расчёта.
Строка принимается, только если заполнены цена и ссылка на счёт.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from app.services.bazis_working_library import (
    LIBRARY_ALTERNATIVE_MATERIALS,
    library_alternative_price_items,
)


def _clean(value: Any) -> str:
    return " ".join(
        str(value or "").replace("\r", " ").replace("\n", " ").split()
    )


def load_price_rows(path: str | Path) -> list[dict[str, Any]]:
    target = Path(path)
    if target.suffix.casefold() == ".json":
        payload = json.loads(target.read_text(encoding="utf-8"))
        return list(payload.get("rows") if isinstance(payload, dict) else payload)
    with target.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def confirmed_overlay_from_rows(
    rows: list[dict[str, Any]],
    *,
    next_id: int = 92001,
    require_complete: bool = False,
) -> dict[str, Any]:
    """Собрать позиции/сопоставления только из подтверждённых строк."""
    known = {
        _clean(row["source_name"]): row
        for row in LIBRARY_ALTERNATIVE_MATERIALS
    }
    alternative_items = {
        row["internal_id"]: row
        for row in library_alternative_price_items()
    }
    items: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    by_source = {
        _clean(row["source"]): row for row in rows if row.get("source")
    }
    if require_complete:
        missing_sources = [
            source for source in known if source not in by_source
        ]
        if missing_sources:
            raise ValueError(
                "в запросе нет строк для: " + "; ".join(missing_sources)
            )
    for source, row in by_source.items():
        invoice = _clean(row.get("supplier_invoice"))
        try:
            price = float(str(row.get("supplier_unit_price") or "").replace(",", "."))
        except ValueError:
            price = 0.0
        if price <= 0 or not invoice:
            rejected.append({
                "source": source,
                "reason": "нет цены или ссылки на счёт поставщика",
            })
            continue
        reference = known.get(source)
        if reference is None:
            rejected.append({"source": source, "reason": "неизвестный источник"})
            continue
        template = dict(alternative_items.get(reference["article"]) or {})
        article = _clean(row.get("supplier_article")) or (
            "SUP-" + str(reference["article"]).replace("ALT-", "")
        )
        item = {
            **template,
            "id": next_id,
            "internal_id": article,
            "sku": article,
            "article": article,
            "name": (
                f"{_clean(source)} — цена поставщика "
                f"({invoice})"
            ),
            "category": "hardware",
            "brand": "поставщик",
            "unit_price": price,
            "price_unit": row.get("unit") or reference.get("unit"),
            "price_source": f"supplier_invoice:{invoice}",
            "confirmation_status": "confirmed",
            "metadata_json": {
                "alternative": False,
                "supplier_invoice": invoice,
                "source": source,
            },
        }
        items.append(item)
        matches.append({
            "source_name": reference["source_name"],
            "source_category": "hardware",
            "source_unit": row.get("unit") or reference.get("unit"),
            "price_item_id": next_id,
            "grade": "confirmed",
            "confirmed_by": f"supplier_invoice:{invoice}",
            "note": f"подтверждено счётом поставщика {invoice}",
            "spec_basis": "supplier_invoice",
            "match_kind": "invoice",
        })
        next_id += 1
    return {
        "items": items,
        "matches": matches,
        "rejected": rejected,
        "next_id": next_id,
    }


def catalog_with_supplier_prices(
    catalog: dict[str, list[dict[str, Any]]],
    overlay: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    result = {key: list(value) for key, value in (catalog or {}).items()}
    result.setdefault("supplier", []).extend(overlay["items"])
    return result


__all__ = [
    "catalog_with_supplier_prices",
    "confirmed_overlay_from_rows",
    "load_price_rows",
]
