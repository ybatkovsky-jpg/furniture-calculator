"""Сводка итоговой приёмки заказа REAL-KITCHEN-02 для Web-интерфейса.

Только читает уже посчитанные артефакты (ORDER_*, манифест сборки,
рабочую библиотеку). Новых цен и коэффициентов здесь нет.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services.bazis_working_library import (
    LIBRARY_DIR,
    load_library,
)

TIERS = ("base", "standard", "comfort")
TIER_LABELS = {
    "base": "Стандарт",
    "standard": "Премиум",
    "comfort": "VIP",
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _order_configurations() -> dict[str, dict]:
    path = LIBRARY_DIR / "ORDER_CONFIGURATIONS_2026-12-15.json"
    if not path.is_file():
        return {}
    data = _load(path)
    return {
        str(item.get("tier")): item
        for item in data.get("configurations") or []
    }


def order_visual_path(tier: str) -> Path | None:
    config = _order_configurations().get(tier) or {}
    name = config.get("visualization_file")
    if not name:
        return None
    path = LIBRARY_DIR / str(name)
    return path if path.is_file() else None


def _assembly() -> dict:
    path = (
        LIBRARY_DIR / "kitchen_v4"
        / "KITCHEN_V4_ASSEMBLY_2026-12-15.json"
    )
    return _load(path) if path.is_file() else {}


def _blocking_issues(
    order: dict, tier: str, assembly: dict
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    missing = order.get("missing") or []
    assumptions = order.get("assumptions") or []
    unverified = order.get("unverified_quantities") or []
    lines = order.get("procurement", {}).get("lines") or []
    alternative = [
        line for line in lines if line.get("alternative_price")
    ]
    if not order.get("complete"):
        issues.append({
            "code": "purchase_incomplete",
            "severity": "blocking",
            "message": (
                "Закупка неполная: "
                f"missing={len(missing)}, допущений={len(assumptions)}, "
                f"неподтверждённых количеств={len(unverified)}."
            ),
        })
    for item in missing[:9]:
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
    for item in assumptions[:5]:
        issues.append({
            "code": "purchase_assumption",
            "severity": "blocking",
            "message": str(item.get("basis") or item.get("reason") or item),
        })
    for item in unverified[:5]:
        issues.append({
            "code": "quantity_unverified",
            "severity": "blocking",
            "message": (
                "Количество не подтверждено: "
                f"{item.get('source')} ({item.get('reason')})"
            ),
        })
    library = load_library()
    approvals = [
        record for record in library.get("constructions") or []
        if record.get("approval_status") == "approved"
    ]
    if len(approvals) < 8:
        issues.append({
            "code": "technologist_acceptance_pending",
            "severity": "blocking",
            "message": (
                "Фактическая подпись технолога не проставлена: "
                f"утверждено конструкций {len(approvals)} из 8; "
                "production_verified=false."
            ),
        })
    u3 = LIBRARY_DIR / "U3_PARTITION_ACCEPTANCE_2026-12-15.json"
    if u3.is_file():
        u3_data = _load(u3)
        if not u3_data.get("production_verified"):
            issues.append({
                "code": "u3_partition_acceptance_pending",
                "severity": "blocking",
                "message": (
                    "Чертёж U3 с шестью петлями и планками передан "
                    "технологу; подпись не проставлена."
                ),
            })
    if not assembly.get("b3d"):
        issues.append({
            "code": "single_b3d_missing",
            "severity": "blocking",
            "message": "Единая сборка кухни B3D не найдена.",
        })
    client_price = order.get("client_price") or {}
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


def acceptance_payload(tier: str = "base") -> dict[str, Any]:
    tier = tier if tier in TIERS else "base"
    order_path = (
        LIBRARY_DIR
        / f"ORDER_{tier.upper()}_2026-12-15.json"
    )
    if not order_path.is_file():
        raise FileNotFoundError(order_path)
    order = _load(order_path)
    assembly = _assembly()
    procurement = order.get("procurement") or {}
    financial = order.get("financial") or {}
    lines = procurement.get("lines") or []
    products = (order.get("specification") or {}).get("products") or []
    panel_rows = [
        panel for product in products for panel in product.get("panels") or []
    ]
    nesting = procurement.get("nesting") or []
    visual = order_visual_path(tier)
    config = _order_configurations().get(tier) or {}
    issues = _blocking_issues(order, tier, assembly)
    alternative_path = (
        LIBRARY_DIR
        / f"ORDER_{tier.upper()}_ALTERNATIVE_2026-12-15.json"
    )
    alternative = _load(alternative_path) if alternative_path.is_file() else {}
    alternative_financial = alternative.get("financial") or {}
    alternative_scenario = {
        "available": bool(alternative),
        "purchase_known": alternative_financial.get("purchase_known"),
        "purchase_confirmed": alternative_financial.get("purchase_confirmed"),
        "purchase_alternative": alternative_financial.get(
            "purchase_alternative"
        ),
        "missing_count": len(alternative.get("missing") or []),
        "complete": alternative.get("complete"),
        "note": alternative.get("alternative", {}).get("note") if isinstance(
            alternative.get("alternative"), dict
        ) else None,
    }
    return {
        "project": "REAL-KITCHEN-02",
        "version": 4,
        "tier": tier,
        "tier_name": TIER_LABELS.get(tier, tier),
        "status": "blocked" if issues else "ready_for_acceptance",
        "production_verified": False,
        "geometry": {
            "total_panels": assembly.get("total_panels"),
            "b3d": assembly.get("b3d"),
            "modules": assembly.get("modules") or [],
            "positions": assembly.get("positions") or {},
            "preview": "kitchen_v4/REAL_KITCHEN_02_v4_preview.png",
            "blend": "kitchen_v4/REAL_KITCHEN_02_v4.blend",
            "u3_drawing_pdf": "U3_PARTITION_ACCEPTANCE_2026-12-15.pdf",
            "u3_drawing_svg": "U3_PARTITION_ACCEPTANCE_2026-12-15.svg",
        },
        "detailing": {
            "panel_count": len(panel_rows),
            "product_count": len(products),
            "products": [
                {
                    "module": product.get("article")
                    or product.get("name"),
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
            "purchase_known": financial.get("purchase_known"),
            "purchase_confirmed": financial.get("purchase_confirmed"),
            "purchase_alternative": financial.get("purchase_alternative"),
            "purchase_assumed": financial.get("purchase_assumed"),
            "purchase_unverified_quantity": financial.get(
                "purchase_unverified_quantity"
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
            "assumptions": procurement.get("assumptions") or [],
        },
        "cost": {
            "components": order.get("components") or {},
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
            "order_svg": (
                f"/api/working-library/acceptance/visual/{tier}"
                if visual else None
            ),
            "order_svg_file": visual.name if visual else None,
            "preview": "/api/working-library/acceptance/asset/preview",
            "b3d": "/api/working-library/acceptance/asset/b3d",
            "blend": "/api/working-library/acceptance/asset/blend",
            "u3_pdf": "/api/working-library/acceptance/asset/u3-pdf",
            "snapshot_file": config.get("snapshot_file"),
        },
        "blocking_issues": issues,
        "blocking_count": len(issues),
        "alternative_scenario": alternative_scenario,
        "tiers": [
            {"tier": key, "name": TIER_LABELS[key]}
            for key in TIERS
        ],
    }
