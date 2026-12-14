"""Эксперименты audit: изоляция заказов, перезапись, отсутствие delete/open, заморозка КП."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TMP_DB = ROOT / "_audit_work" / "2026-12-14" / "tmp_orders.db"
if TMP_DB.exists():
    TMP_DB.unlink()

from app.config import settings

settings.database_url = f"sqlite+aiosqlite:///{TMP_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from app.web.server import app  # noqa: E402

client = TestClient(app)

PAYLOAD = {
    "customer": {"id": "C1", "name": "Клиент"},
    "property": {"id": "P1", "address": "Объект"},
    "products": [
        {"id": "P01", "name": "Тумба", "room": "Кухня", "material": 6650, "edge": 519,
         "facade": 5130, "hardware": 1604, "countertop": 1105},
        {"id": "P02", "name": "Шкаф", "room": "Спальня", "material": 6650, "edge": 519,
         "facade": 5130, "hardware": 1604, "countertop": 1105},
    ],
    "trips": 1,
}


def j(resp):
    try:
        return resp.json()
    except Exception:
        return resp.text[:200]


print("=" * 70)
print("W1. Изоляция заказов: alice создаёт, bob читает/перезаписывает")
print("=" * 70)
A = {"X-Client-Id": "alice"}
B = {"X-Client-Id": "bob"}
r = client.post("/api/orders/audit-1", json=PAYLOAD, headers=A)
print("alice save:", r.status_code)
r = client.get("/api/orders/audit-1", headers=B)
print("bob read alice order:", r.status_code, j(r))
changed = dict(PAYLOAD)
changed["products"] = PAYLOAD["products"][:1]
changed["products"][0]["name"] = "ПЕРЕЗАПИСАНО БОБОМ"
r = client.post("/api/orders/audit-1", json=changed, headers=B)
print("bob overwrite alice order:", r.status_code)
r = client.get("/api/orders/audit-1", headers=A)
print("alice read after bob write:", r.status_code, j(r))
r = client.get("/api/orders/audit-1", headers={"X-Client-Id": "local"})
print("local read:", r.status_code)
r = client.get("/api/orders/audit-1")
print("no header read:", r.status_code)

print()
print("=" * 70)
print("W2. Удаление заказа и открытие/редактирование через UI")
print("=" * 70)
for method in ("delete",):
    r = getattr(client, method)("/api/orders/audit-1", headers=A)
    print(f"{method.upper()} /api/orders/audit-1:", r.status_code)
r = client.get("/order")
html = r.text
print("GET /order:", r.status_code, "bytes:", len(html))
for marker in ("open(", "load(", "редактир", "Удалить", "del(", "versions", "approve"):
    print(f"  marker {marker!r}:", marker in html)
r = client.get("/api/orders/audit-1", headers=B)
print("GET order JSON keys:", sorted(j(r).keys()))
print("stored products after overwrite:",
      [p["name"] for p in j(r)["stored"]["products"]])

print()
print("=" * 70)
print("W3. Утверждение КП и заморозка после изменения")
print("=" * 70)
r = client.post("/api/orders/audit-1/approve", json={"approved_by": "manager"}, headers=B)
print("approve:", r.status_code)
first = client.get("/api/orders/audit-1/kp", headers=B).json()
print("KP frozen:", first.get("frozen"), "version:", first.get("version"))
changed2 = dict(PAYLOAD)
changed2["products"] = PAYLOAD["products"][:1]
changed2["products"][0]["material"] = 999999
r = client.post("/api/orders/audit-1", json=changed2, headers=B)
print("save after approve:", r.status_code)
kp2 = client.get("/api/orders/audit-1/kp", headers=B).json()
print("KP after save: frozen=", kp2.get("frozen"), "same=", kp2.get("markdown") == first.get("markdown"))
print("versions count:", len(client.get("/api/orders/audit-1/versions", headers=B).json()["versions"]))

print()
print("=" * 70)
print("W4. Сумма строк КП vs итог (скидка отсутствует в заказе)")
print("=" * 70)
r = client.post("/api/orders/audit-kp", json=PAYLOAD, headers={"X-Client-Id": "local"})
kp = client.get("/api/orders/audit-kp/kp", headers={"X-Client-Id": "local"}).json()
print(kp["markdown"])
