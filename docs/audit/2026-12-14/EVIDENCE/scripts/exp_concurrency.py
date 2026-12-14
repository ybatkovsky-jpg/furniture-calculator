"""G: конкурентная запись одного заказа и поведение версий."""
from __future__ import annotations

import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app.services.order_store as store

td = Path(tempfile.mkdtemp())
db = td / "orders.db"
errors: list[str] = []
versions: list[int] = []


def worker(n: int) -> None:
    try:
        store.save_order("same", [{"id": f"P{n}"}], totals={"final_cash": n},
                         owner=f"user{n}", database_path=db)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{type(exc).__name__}: {exc}")


threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
for t in threads:
    t.start()
for t in threads:
    t.join()

row = store.load_order("same", database_path=db)
print("errors:", len(errors))
for e in errors[:5]:
    print("  ", e)
print("versions:", [v.get("version") for v in row["versions"]])
print("owner final:", row["owner"], "products final:", [p.get("id") for p in row["products"]])
print("distinct version_no:", sorted({v.get("version") for v in row["versions"]}))
