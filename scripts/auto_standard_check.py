"""P2: автоматический состав в коммерческой комплектации «Стандарт»."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.services.calc_engine import calculate_full_cost
from app.services.price_book import load_price_book_sync
from app.web.server import DB_PATH

C_BASE = 91394.0
RESULT = Path("temp/vlm_yusiti_p2b/result.json")


def _pick(connection, category: str, like: str):
    row = connection.execute(
        "select * from price_items where is_active=1 and category=? "
        "and name like ? and unit_price is not null "
        "order by unit_price asc limit 1",
        (category, f"%{like}%"),
    ).fetchone()
    return dict(row) if row else None


def _material(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "price": row["unit_price"],
        "price_unit": row["price_unit"],
        "thickness_mm": row["thickness_mm"],
        "brand": row["brand"],
        "sheet_width_mm": row["sheet_width_mm"],
        "sheet_height_mm": row["sheet_height_mm"],
    }


def main() -> int:
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        picks = {
            "ldsp": _pick(connection, "ЛДСП", "LAMARTY"),
            "edge": _pick(connection, "Кромка", "EGGER 0,8"),
            "facades": _pick(connection, "Фасады", "МАТОВЫЙ"),
            "hinges": _pick(connection, "Петли", "Боярд"),
            "drawers": _pick(connection, "Ящики", "Avantech"),
            "handles": _pick(connection, "Ручки", ""),
        }
    finally:
        connection.close()
    modules = json.loads(RESULT.read_text(encoding="utf-8"))["recognition"][
        "modules_payload"
    ]
    materials = {
        key: _material(picks[key]) for key in ("ldsp", "edge", "facades")
    }
    hardware = {
        "hinges": {
            "id": picks["hinges"]["id"],
            "name": picks["hinges"]["name"],
            "price": picks["hinges"]["unit_price"],
        },
        "drawers": {
            "id": picks["drawers"]["id"],
            "name": picks["drawers"]["name"],
            "price": picks["drawers"]["unit_price"],
        },
        "handles": {
            "id": picks["handles"]["id"],
            "name": picks["handles"]["name"],
            "price": picks["handles"]["unit_price"],
        },
    }
    result = calculate_full_cost(
        modules,
        materials,
        hardware,
        [],
        zone_type="Кухня",
        price_book=load_price_book_sync(DB_PATH),
    )
    cost = float(result.cost_breakdown.cost_price)
    payload = {
        "cost_price": round(cost, 2),
        "final_cash": round(float(result.cost_breakdown.final_cash), 2),
        "error_to_C": round(abs(cost - C_BASE) / C_BASE * 100, 2),
        "can_issue_kp": bool(result.can_issue_kp),
        "materials": {
            key: picks[key]["name"] if picks[key] else None for key in picks
        },
    }
    Path("temp/auto_standard.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
