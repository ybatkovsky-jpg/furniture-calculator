"""Сводка итоговой приёмки по конкретному заказу и версии снимка.

Новых цен и коэффициентов здесь нет: сервис читает выбранный
``ORDER_*_SNAPSHOT_*.json``, манифест фактической сборки B3D и
опубликованную библиотеку. Заказ и версия снимка задаются явно.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services.bazis_order_registry import (
    find_geometry_manifest,
    load_registry,
    resolve_snapshot,
    snapshot_path,
)
from app.services.bazis_working_library import LIBRARY_DIR, load_library


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(LIBRARY_DIR.resolve()))
    except ValueError:
        return str(path)


def acceptance_files(entry: dict[str, Any]) -> dict[str, Path]:
    """Файлы, доступные для скачивания у выбранного снимка."""
    files: dict[str, Path] = {
        "snapshot": snapshot_path(entry),
    }
    visualization = entry.get("visualization_file")
    if visualization:
        path = LIBRARY_DIR / str(visualization)
        if path.is_file():
            files["order_svg"] = path
    found = find_geometry_manifest(
        str(entry.get("order_id")),
        int(entry.get("order_version") or 0) or None,
    )
    if found:
        _manifest_path, manifest = found
        b3d = (manifest.get("b3d") or {}).get("file")
        if b3d:
            path = LIBRARY_DIR / str(b3d)
            if path.is_file():
                files["b3d"] = path
                folder = path.parent
                for pattern, key in (
                    ("*.blend", "blend"),
                    ("*preview*.png", "preview"),
                ):
                    match = next(iter(sorted(folder.glob(pattern))), None)
                    if match is not None:
                        files[key] = match
    return files


def _blocking_issues(
    entry: dict[str, Any], config: dict[str, Any], files: dict[str, Path]
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    procurement = config.get("procurement") or {}
    missing = procurement.get("missing") or []
    assumptions = (
        procurement.get("assumptions") or config.get("assumptions") or []
    )
    unverified = (
        procurement.get("unverified_quantities")
        or config.get("unverified_quantities")
        or []
    )
    lines = procurement.get("lines") or []
    alternative = [
        line for line in lines
        if line.get("alternative_price")
        or line.get("cost_class") == "alternative"
    ]
    if not config.get("complete"):
        issues.append({
            "code": "purchase_incomplete",
            "severity": "blocking",
            "message": (
                "Закупка неполная: "
                f"missing={len(missing)}, допущений={len(assumptions)}, "
                f"неподтверждённых количеств={len(unverified)}."
            ),
        })
    for item in missing[:20]:
        issues.append({
            "code": "purchase_missing_source",
            "severity": "blocking",
            "source": item.get("source"),
            "reason": item.get("reason"),
            "message": (
                "Нет подтверждённой цены: "
                f"{str(item.get('source') or '').replace(chr(13), ' ')}"
            ),
        })
    if alternative:
        issues.append({
            "code": "alternative_prices_not_confirmed",
            "severity": "blocking",
            "count": len(alternative),
            "message": (
                f"{len(alternative)} строк — альтернативные цены; они не "
                "входят в purchase_confirmed и не могут закрыть заказ."
            ),
        })
    for item in assumptions[:8]:
        if isinstance(item, dict):
            message = str(
                item.get("basis")
                or item.get("reason")
                or item.get("characteristic")
                or item
            )
        else:
            message = str(item)
        issues.append({
            "code": "purchase_assumption",
            "severity": "blocking",
            "message": message,
        })
    for item in unverified[:8]:
        issues.append({
            "code": "quantity_unverified",
            "severity": "blocking",
            "message": (
                "Количество не подтверждено: "
                f"{item.get('source') if isinstance(item, dict) else item}"
            ),
        })
    library = load_library()
    constructions = library.get("constructions") or []
    approved = [
        record for record in constructions
        if record.get("approval_status") == "approved"
    ]
    if len(approved) < len(constructions):
        issues.append({
            "code": "technologist_acceptance_pending",
            "severity": "blocking",
            "message": (
                "Фактическая подпись технолога не проставлена: "
                f"утверждено конструкций {len(approved)} из "
                f"{len(constructions)}; production_verified=false."
            ),
        })
    if "b3d" not in files:
        issues.append({
            "code": "geometry_manifest_missing",
            "severity": "blocking",
            "message": "Единая сборка B3D для заказа и версии не найдена.",
        })
    client_price = config.get("client_price") or {}
    if not client_price.get("available"):
        issues.append({
            "code": "client_price_blocked",
            "severity": "blocking",
            "message": (
                "Итоговая цена клиенту заблокирована: "
                + "; ".join(client_price.get("blocking_reasons") or [])
            ),
        })
    return issues


def acceptance_payload(
    *,
    order_id: str | None = None,
    snapshot_id: str | None = None,
    tier: str | None = None,
) -> dict[str, Any]:
    registry = load_registry()
    if not order_id:
        orders = registry.get("orders") or {}
        if not orders:
            raise FileNotFoundError("реестр заказов пуст")
        order_id = next(iter(orders))
    entry = resolve_snapshot(
        registry,
        order_id=order_id,
        snapshot_id=snapshot_id,
        tier=tier,
    )
    snapshot_file = snapshot_path(entry)
    snapshot = _load(snapshot_file)
    config = snapshot.get("configuration") or {}
    financial = config.get("financial") or {}
    procurement = config.get("procurement") or {}
    products = (config.get("specification") or {}).get("products") or []
    panel_rows = [
        panel for product in products for panel in product.get("panels") or []
    ]
    nesting = procurement.get("nesting") or []
    lines = procurement.get("lines") or []
    files = acceptance_files(entry)
    issues = _blocking_issues(entry, config, files)
    geometry_found = find_geometry_manifest(
        str(entry["order_id"]),
        int(entry.get("order_version") or 0) or None,
    )
    geometry_manifest = geometry_found[1] if geometry_found else {}
    order_snapshots = [
        {
            "snapshot_id": item.get("snapshot_id"),
            "snapshot_short": item.get("snapshot_short"),
            "tier": item.get("tier"),
            "tier_name": item.get("tier_name"),
            "kind": item.get("kind"),
            "complete": item.get("complete"),
            "order_version": item.get("order_version"),
        }
        for item in (registry.get("orders") or {}).get(
            str(entry["order_id"]), {}
        ).get("snapshots", [])
    ]
    return {
        "project": entry["order_id"],
        "order_id": entry["order_id"],
        "version": entry["order_version"],
        "order_version": entry["order_version"],
        "snapshot_id": entry["snapshot_id"],
        "snapshot_short": entry["snapshot_short"],
        "snapshot_file": entry["snapshot_file"],
        "snapshot_kind": entry["kind"],
        "tier": entry["tier"],
        "tier_name": entry["tier_name"],
        "status": "blocked" if issues else "ready_for_acceptance",
        "production_verified": False,
        "geometry": {
            "total_panels": geometry_manifest.get("total_panels"),
            "b3d": geometry_manifest.get("b3d"),
            "modules": geometry_manifest.get("modules") or [],
            "positions": geometry_manifest.get("positions") or {},
            "available_assets": sorted(files.keys()),
        },
        "detailing": {
            "panel_count": len(panel_rows),
            "product_count": len(products),
            "products": [
                {
                    "module": product.get("article") or product.get("name"),
                    "name": product.get("name"),
                    "panels": len(product.get("panels") or []),
                }
                for product in products
            ],
            "panels": [
                {
                    "name": panel.get("name"),
                    "material": panel.get("material"),
                    "length_mm": panel.get("length_mm"),
                    "width_mm": panel.get("width_mm"),
                    "thickness_mm": panel.get("thickness_mm"),
                    "quantity": panel.get("quantity"),
                }
                for panel in panel_rows
            ],
        },
        "cutting": {
            "total_sheets": sum(int(row.get("sheets") or 0) for row in nesting),
            "groups": len(nesting),
            "nesting": [
                {
                    "key": row.get("key"),
                    "source": row.get("source"),
                    "sheets": row.get("sheets"),
                    "waste_percent": row.get("waste_percent"),
                    "sheet_format_mm": row.get("sheet_format_mm"),
                }
                for row in nesting
            ],
        },
        "procurement": {
            "purchase_known": financial.get(
                "purchase_known", procurement.get("known_purchase_cost_rub")
            ),
            "purchase_confirmed": financial.get(
                "purchase_confirmed",
                procurement.get("confirmed_purchase_cost_rub"),
            ),
            "purchase_alternative": financial.get(
                "purchase_alternative",
                procurement.get("alternative_purchase_cost_rub"),
            ),
            "purchase_assumed": financial.get(
                "purchase_assumed",
                procurement.get("assumed_characteristic_cost_rub"),
            ),
            "purchase_unverified_quantity": financial.get(
                "purchase_unverified_quantity",
                procurement.get("unverified_quantity_cost_rub"),
            ),
            "lines_total": len(lines),
            "lines": [
                {
                    "article": line.get("article"),
                    "source": line.get("source"),
                    "price_name": line.get("price_name"),
                    "quantity": line.get("quantity"),
                    "unit": line.get("unit"),
                    "unit_price_rub": line.get("unit_price_rub"),
                    "amount_rub": line.get("amount_rub"),
                    "cost_class": line.get("cost_class"),
                    "alternative_price": line.get("alternative_price"),
                }
                for line in lines
            ],
            "missing": procurement.get("missing") or [],
            "unverified_quantities": procurement.get(
                "unverified_quantities"
            ) or [],
            "assumptions": procurement.get("assumptions")
            or config.get("assumptions")
            or [],
        },
        "cost": {
            "components": config.get("components") or {},
            "manufacturing": financial.get("manufacturing"),
            "installation": financial.get("installation"),
            "design": financial.get("design"),
            "overhead": financial.get("overhead"),
            "measurement": financial.get("measurement"),
            "delivery_client": financial.get("delivery_client"),
            "subtotal": financial.get("subtotal"),
        },
        "profit": {
            "profit": financial.get("profit"),
            "salaries": financial.get("salaries"),
            "furniture_cash": financial.get("furniture_cash"),
            "final_cash": financial.get("final_cash"),
            "final_noncash": financial.get("final_noncash"),
        },
        "visualization": {
            "order_svg_file": _relative(files["order_svg"])
            if "order_svg" in files else None,
            "preview_file": _relative(files["preview"])
            if "preview" in files else None,
            "b3d_file": _relative(files["b3d"])
            if "b3d" in files else None,
            "blend_file": _relative(files["blend"])
            if "blend" in files else None,
            "snapshot_file": _relative(files["snapshot"])
            if "snapshot" in files else None,
            "available_assets": sorted(files.keys()),
        },
        "blocking_issues": issues,
        "blocking_count": len(issues),
        "order_snapshots": order_snapshots,
        "note": (
            "Приёмка привязана к order_id и snapshot_id. Данные — "
            f"{entry['snapshot_file']}; рабочая БД и политика не менялись."
        ),
    }
