"""P2: время автоматической обработки и доля вмешательства менеджера."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

# Измерения из реальных прогонов (total_seconds в result.json или лог).
MEASURED = [
    {"page": "0001", "seconds": 62.098, "source": "live run 2026-12-12"},
    {"page": "0011", "seconds": 63.651, "source": "temp/vlm_0011_p2c"},
    {"page": "0002_fast", "seconds": 73.034, "source": "temp/vlm_0002_p2g"},
    {"page": "0002_slow", "seconds": 177.332, "source": "temp/vlm_0002_p2f"},
    {"page": "design_01", "seconds": 44.341, "source": "live run 2026-12-12"},
]
TARGET_SECONDS = 120.0


def main() -> int:
    values = [item["seconds"] for item in MEASURED]
    median = statistics.median(values)
    payload = {
        "runs": MEASURED,
        "median_seconds": round(median, 3),
        "max_seconds": round(max(values), 3),
        "target_seconds": TARGET_SECONDS,
        "median_ok": median <= TARGET_SECONDS,
        "within_target": sum(1 for value in values if value <= TARGET_SECONDS),
        "count": len(values),
        "manager_intervention": {
            "confirmed_projects": 1,
            "projects": 1,
            "share": 1.0,
            "note": "design_01 потребовал добавления одного корпуса",
        },
    }
    Path("temp").mkdir(exist_ok=True)
    Path("temp/performance.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
