"""Этап B: расчётное ядро без VLM на подтверждённой модели."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.services.calc_engine import calculate_full_cost  # noqa: E402
from app.web import server  # noqa: E402

RESULT = Path("temp/vlm_yusiti_p2b/result.json")
C_BASE = 91394.0
BOOK = 140899.0


def main() -> int:
    source = json.loads(RESULT.read_text(encoding="utf-8"))
    modules = list(source["recognition"]["modules_payload"])
    modules.append(
        {
            "type": "lower_base",
            "width": 600,
            "depth": 560,
            "height": 720,
            "quantity": 1,
            "facades": {"count": 1},
            "drawers": {"count": 0},
            "source": "manager",
            "assumptions": ["подтверждённый нижний корпус"],
        }
    )
    materials, hardware = server.default_materials()
    price_book = server.load_price_book_sync(server.DB_PATH)
    started = time.perf_counter()
    result = calculate_full_cost(
        modules,
        materials,
        hardware,
        [],
        zone_type="Кухня",
        price_book=price_book,
    )
    seconds = round(time.perf_counter() - started, 3)
    line_sum = round(sum(line.amount for line in result.lines), 2)
    cost = round(result.cost_breakdown.cost_price, 2)
    payload = {
        "modules": len(modules),
        "bom_modules": len(result.bom),
        "bom_parts": sum(len(item.parts) for item in result.bom),
        "sheets": result.sheets_calc.total_sheets,
        "edge_m": round(
            sum(float(item.get("length_m") or 0) for item in result.edge_calc.breakdown.values()),
            2,
        ),
        "hinges": result.hardware_calc.hinges_total,
        "drawers": result.hardware_calc.drawers_total,
        "cost_price": cost,
        "final_cash": round(result.cost_breakdown.final_cash, 2),
        "line_sum": line_sum,
        "line_sum_gap": round(abs(line_sum - cost), 2),
        "missing_prices": list(result.missing_prices),
        "can_issue_kp": bool(result.can_issue_kp),
        "seconds": seconds,
        "error_to_C": round(abs(cost - C_BASE) / C_BASE * 100, 2),
        "error_to_book": round(abs(cost - BOOK) / BOOK * 100, 2),
        "checks": {
            "line_sum_matches": abs(line_sum - cost) <= 1.0,
            "no_missing_prices": not result.missing_prices,
            "bom_not_empty": bool(result.bom),
            "can_issue": bool(result.can_issue_kp),
        },
    }
    Path("temp").mkdir(exist_ok=True)
    Path("temp/core_acceptance.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Расчётное ядро без VLM — 2026-12-13",
        "",
        f"Подтверждённых модулей: **{payload['modules']}**; BOM-модулей: "
        f"**{payload['bom_modules']}**, деталей: **{payload['bom_parts']}**.",
        "",
        "| Показатель | Значение |",
        "|---|---|",
        f"| Листы | {payload['sheets']} |",
        f"| Кромка, м | {payload['edge_m']} |",
        f"| Петли | {payload['hinges']} |",
        f"| Ящики | {payload['drawers']} |",
        f"| Себестоимость | {payload['cost_price']:.2f} ₽ |",
        f"| Сумма строк | {payload['line_sum']:.2f} ₽ |",
        f"| Расхождение строк | {payload['line_sum_gap']:.2f} ₽ |",
        f"| Ошибка к C | {payload['error_to_C']:.2f} % |",
        f"| Ошибка к книге | {payload['error_to_book']:.2f} % |",
        f"| Время | {payload['seconds']:.3f} с |",
        "",
        "Строки без цены: " + (", ".join(payload["missing_prices"]) or "нет"),
        "",
        "Проверки: " + ", ".join(
            f"{key}={'ok' if value else 'FAIL'}"
            for key, value in payload["checks"].items()
        ),
    ]
    Path("docs/core_acceptance_2026-12-13.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if all(payload["checks"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
