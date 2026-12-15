"""Собрать реестр заказов и версий расчётных снимков."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_order_registry import write_registry


def main() -> int:
    registry = write_registry()
    print(json.dumps({
        "orders": {
            order_id: {
                "versions": order["versions"],
                "snapshots": [
                    {
                        "snapshot_id": item["snapshot_short"],
                        "tier": item["tier"],
                        "kind": item["kind"],
                    }
                    for item in order["snapshots"]
                ],
            }
            for order_id, order in registry["orders"].items()
        },
        "count": len(registry["snapshots"]),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
