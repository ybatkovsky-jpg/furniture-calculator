"""P2: полуавтоматическое подтверждение дизайн-проекта через Web API."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app.web import server

RESULT = Path("temp/vlm_yusiti_p2b/result.json")
C_BASE = 91394.0
BOOK = 140899.0


def main() -> int:
    result = json.loads(RESULT.read_text(encoding="utf-8"))
    modules = list(result["recognition"]["modules_payload"])
    quote_id = "design-semi-auto"
    server.QUOTES[quote_id] = {
        "quote": {},
        "modules": modules,
        "zone": "Кухня",
        "image": None,
    }
    client = TestClient(server.app)

    started = time.perf_counter()
    page = client.get(f"/confirmation/{quote_id}")
    review_seconds = round(time.perf_counter() - started, 3)
    assert page.status_code == 200

    auto_started = time.perf_counter()
    auto = client.post(f"/api/recalc/{quote_id}", json={"modules": modules})
    auto_seconds = round(time.perf_counter() - auto_started, 3)
    assert auto.status_code == 200, auto.text

    confirmed = list(modules)
    confirmed.append(
        {
            "type": "lower_base",
            "width": 600,
            "depth": 560,
            "height": 720,
            "quantity": 1,
            "facades": {"count": 1},
            "drawers": {"count": 0},
            "source": "manager",
            "assumptions": ["добавлен пропущенный нижний корпус (мойка/варочная)"],
        }
    )
    manual_started = time.perf_counter()
    manual = client.post(f"/api/recalc/{quote_id}", json={"modules": confirmed})
    manual_seconds = round(time.perf_counter() - manual_started, 3)
    assert manual.status_code == 200, manual.text

    auto_cost = float(auto.json()["totals"]["cost_price"])
    manual_cost = float(manual.json()["totals"]["cost_price"])
    auto_cash = float(auto.json()["totals"]["final_cash"])
    manual_cash = float(manual.json()["totals"]["final_cash"])
    approval = client.post(
        f"/api/quotes/{quote_id}/approve",
        json={"approved_by": "manager"},
    )
    export = {"approval_status": approval.status_code}
    out_dir = Path("output")
    out_dir.mkdir(exist_ok=True)
    excel = client.get(f"/api/excel/{quote_id}")
    if excel.status_code == 200:
        (out_dir / "semi_auto_design.xlsx").write_bytes(excel.content)
        export["excel_bytes"] = len(excel.content)
    pdf = client.post(
        f"/api/kp-pdf/{quote_id}",
        data={"payload": json.dumps({"variants": ["Базовая", "Стандарт", "Комфорт"]})},
    )
    if pdf.status_code == 200:
        (out_dir / "semi_auto_design.pdf").write_bytes(pdf.content)
        export["pdf_bytes"] = len(pdf.content)
    else:
        export["pdf_status"] = pdf.status_code
        export["pdf_error"] = pdf.text[:300]
    payload = {
        "auto": {
            "cost_price": auto_cost,
            "final_cash": auto_cash,
            "error_to_C": round(abs(auto_cost - C_BASE) / C_BASE * 100, 2),
            "error_to_book": round(abs(auto_cost - BOOK) / BOOK * 100, 2),
            "seconds": auto_seconds,
        },
        "confirmed": {
            "cost_price": manual_cost,
            "final_cash": manual_cash,
            "error_to_C": round(abs(manual_cost - C_BASE) / C_BASE * 100, 2),
            "error_to_book": round(abs(manual_cost - BOOK) / BOOK * 100, 2),
            "seconds": manual_seconds,
            "modules": len(confirmed),
            "can_issue_kp": bool(manual.json().get("can_issue_kp")),
        },
        "review_seconds": review_seconds,
        "export": export,
        "targets": {
            "cost_error_le_5": abs(manual_cost - C_BASE) / C_BASE <= 0.05,
            "time_le_120": auto_seconds + manual_seconds <= 120,
            "exports_ok": bool(export.get("excel_bytes") and export.get("pdf_bytes")),
        },
    }
    Path("temp").mkdir(exist_ok=True)
    Path("temp/semi_auto_design.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Полуавтоматическое подтверждение дизайн-проекта — 2026-12-12",
        "",
        f"Автоматически: {auto_cost:.2f} ₽ себестоимости, ошибка к C "
        f"{payload['auto']['error_to_C']:.1f} %, {auto_seconds:.3f} с.",
        "",
        f"После подтверждения (добавлен 1 нижний корпус): {manual_cost:.2f} ₽, "
        f"ошибка к C {payload['confirmed']['error_to_C']:.1f} %, "
        f"ошибка к книге {payload['confirmed']['error_to_book']:.1f} %, "
        f"{manual_seconds:.3f} с.",
        "",
        f"Открытие Web-страницы подтверждения: {review_seconds:.3f} с.",
        "",
        f"Цель ≤5 % к независимой спецификации: "
        f"**{'да' if payload['targets']['cost_error_le_5'] else 'нет'}**.",
        "",
        "C — количества книги по базовому прайсу (91 394 ₽), книга — 140 899 ₽.",
    ]
    Path("docs/semi_auto_design_2026-12-12.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
