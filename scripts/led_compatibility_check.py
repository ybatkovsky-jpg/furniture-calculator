"""P2: совместимость LED-ленты, БП и датчика."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.services.compatibility import LedSpec, check_led

SCENARIOS = [
    ("voltage_ok", LedSpec(length_m=3, strip_voltage=24, psu_voltage=24, psu_watt=150), set()),
    ("voltage_mismatch", LedSpec(length_m=3, strip_voltage=12, psu_voltage=24), {"led_voltage_mismatch"}),
    ("power_overload", LedSpec(length_m=12, strip_voltage=24, psu_voltage=24, psu_watt=100), {"led_power_overload"}),
    (
        "split_supplies",
        LedSpec(length_m=12, strip_voltage=24, psu_voltage=24, psu_watt=100, psu_count=2),
        set(),
    ),
    ("voltage_unknown", LedSpec(length_m=2), {"led_voltage_unknown"}),
    (
        "sensor_mismatch",
        LedSpec(length_m=3, strip_voltage=24, psu_voltage=24, sensor_voltage=12),
        {"led_sensor_voltage_mismatch"},
    ),
    (
        "long_chain",
        LedSpec(length_m=3, strip_voltage=24, psu_voltage=24, chain_length_m=7),
        {"led_chain_too_long"},
    ),
]


def main() -> int:
    results = []
    for name, spec, expected in SCENARIOS:
        codes = {issue.code for issue in check_led(spec)}
        results.append(
            {
                "scenario": name,
                "expected": sorted(expected),
                "actual": sorted(codes),
                "ok": expected.issubset(codes),
            }
        )
    payload = {
        "checks": results,
        "ok": all(item["ok"] for item in results),
        "count": len(results),
    }
    Path("temp").mkdir(exist_ok=True)
    Path("temp/led_compatibility.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# LED-лента и блок питания — 2026-12-12",
        "",
        (f"Сценариев: **{payload['count']}**; все ожидаемые коды получены: "
        f"**{'да' if payload['ok'] else 'нет'}**."),
        "",
        "| Сценарий | Ожидание | Факт | Итог |",
        "|---|---|---|---|",
    ]
    for item in results:
        lines.append(
            f"| {item['scenario']} | {', '.join(item['expected']) or 'нет'} | "
            f"{', '.join(item['actual']) or 'нет'} | "
            f"{'OK' if item['ok'] else 'FAIL'} |"
        )
    Path("docs/led_compatibility_2026-12-12.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
