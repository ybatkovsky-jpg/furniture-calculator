"""Сводка трёх реальных E2E: библиотека против менеджерских данных."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REAL_TO_ORDER = {
    "REAL-01": "ORDER_02",
    "REAL-02": "ORDER_03",
    "REAL-03": "ORDER_04",
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _relative(actual: float | None, reference: float | None) -> float | None:
    if actual is None or reference in (None, 0):
        return None
    return round((actual - reference) / reference, 4)


def main() -> int:
    acceptance = _load(
        ROOT
        / "docs/bazis/working_library"
        / "ORDER_ACCEPTANCE_10_2026-12-15.json"
    )
    original = {row["id"]: row for row in acceptance["rows"]}
    projects = []
    for project_id, order_id in REAL_TO_ORDER.items():
        folder = (
            ROOT / "docs/bazis/working_library/orders" / project_id
        )
        result_path = folder / f"{project_id}_RESULT.json"
        if not result_path.is_file():
            projects.append({
                "project_id": project_id,
                "status": "not_run",
                "independent_order_id": order_id,
            })
            continue
        result = _load(result_path)
        source = _load(
            ROOT / "data/real_projects" / project_id / "CONFIRMED.json"
        )
        web_path = (
            ROOT / "data/real_projects" / project_id
            / "WEB_CONFIRM_SUMMARY.json"
        )
        web = _load(web_path) if web_path.is_file() else {}
        estimate = result.get("estimate") or {}
        financial = estimate.get("financial") or {}
        client_price = estimate.get("client_price") or {}
        ref = original.get(order_id) or {}
        ref_purchase = (ref.get("purchase_cost") or {}).get(
            "manager_cost_price"
        )
        ref_cash = (ref.get("final_price") or {}).get("manager_cash")
        modules = source.get("modules") or []
        doors = sum(
            int((m.get("facades") or {}).get("count") or 0)
            * int(m.get("quantity") or 1)
            for m in modules
        )
        drawers = sum(
            int((m.get("drawers") or {}).get("count") or 0)
            * int(m.get("quantity") or 1)
            for m in modules
        )
        projects.append({
            "project_id": project_id,
            "status": result.get("status"),
            "independent_order_id": order_id,
            "library": {
                "modules": len(modules),
                "doors": doors,
                "drawers": drawers,
                "total_panels": (result.get("geometry") or {}).get(
                    "total_panels"
                ),
                "b3d_file": result.get("b3d_file"),
                "detailing_source": result.get("detailing_source"),
                "client_price_allowed": result.get(
                    "client_price_allowed"
                ),
                "client_price_available": client_price.get("available"),
                "diagnostic_cash": financial.get("final_cash"),
                "diagnostic_noncash": financial.get("final_noncash"),
                "purchase_known": financial.get("purchase_known"),
                "missing_purchase": len(
                    (estimate.get("procurement") or {}).get("missing")
                    or []
                ),
                "blocking": client_price.get("blocking_reasons") or [],
            },
            "independent": {
                "source_order_id": order_id,
                "panel_rows": (ref.get("detailing") or {}).get("panel_rows"),
                "pieces": ref.get("pieces"),
                "manager_purchase": ref_purchase,
                "manager_cash": ref_cash,
            },
            "deviations": {
                "purchase_relative": _relative(
                    financial.get("purchase_known"), ref_purchase
                ),
                "cash_relative": _relative(
                    financial.get("final_cash"), ref_cash
                ),
                "panels_delta": (
                    int((result.get("geometry") or {}).get("total_panels") or 0)
                    - int((ref.get("detailing") or {}).get("panel_rows") or 0)
                ),
            },
            "manual_corrections": web.get("corrections"),
            "web_confirm": {
                "quote_id": web.get("analyze_quote_id"),
                "status": web.get("web_recalc_status"),
                "web_analyze": web.get("web_analyze"),
                "ui_totals_diagnostic": web.get("web_totals"),
            },
        })
    payload = {
        "note": (
            "Сравнение с независимыми менеджерскими деталировкой/сметой. "
            "Суммы library — диагностические, если client_price_available "
            "false: это не окончательная цена клиенту. Web-суммы — "
            "диагностика универсального Web-пересчёта при подтверждении "
            "состава; итоговая B3D-смета считается отдельно."
        ),
        "projects": projects,
    }
    out = (
        ROOT / "docs/bazis/working_library"
        / "REAL_E2E_REPORT_2026-12-16.json"
    )
    out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
