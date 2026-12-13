"""P2-06: раздельные ошибки количества по сопоставимым проектам."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

METRICS = {
    "ldsp_sheets": "ldsp",
    "edge_m": "edge",
    "hdf_sheets": "hdf",
    "hinges": "hinges",
    "drawer_systems": "drawers",
}


def main() -> int:
    data = json.loads(Path("temp/reconstruction_cost.json").read_text(encoding="utf-8"))
    records = list(data.get("accepted") or []) + list(data.get("rejected") or [])
    summary: dict[str, dict] = {}
    for component, manager_key in METRICS.items():
        errors = []
        missing = 0
        matched = 0
        for record in records:
            manager = (record.get("manager") or {}).get("quantities") or {}
            expected = float(manager.get(manager_key) or 0)
            actual = float(
                ((record.get("estimate") or {}).get("components") or {}).get(component)
                or 0
            )
            if expected <= 0:
                continue
            matched += 1
            if actual <= 0:
                missing += 1
                continue
            errors.append(abs(actual - expected) / expected)
        summary[component] = {
            "matched_projects": matched,
            "missing_zero": missing,
            "count": len(errors),
            "mean_error": round(statistics.mean(errors), 4) if errors else None,
            "median_error": round(statistics.median(errors), 4) if errors else None,
            "max_error": round(max(errors), 4) if errors else None,
            "within_10": sum(1 for value in errors if value <= 0.10),
        }
    payload = {
        "projects": len(records),
        "metrics": summary,
        "note": "Ошибки по количеству, не по стоимости; нули считаются пропуском.",
    }
    Path("temp").mkdir(exist_ok=True)
    Path("temp/calibration_metrics.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Раздельные ошибки количества — 2026-12-13",
        "",
        f"Проектов: **{len(records)}**. Сравнение количества, не итоговой суммы.",
        "",
        "| Компонент | Сопоставлено | Нулевых | Средняя | Медиана | Максимум | В ±10 % |",
        "|---|---|---|---|---|---|---|",
    ]
    for component, values in summary.items():
        lines.append(
            f"| {component} | {values['matched_projects']} | "
            f"{values['missing_zero']} | "
            f"{(values['mean_error'] or 0) * 100:.1f} % | "
            f"{(values['median_error'] or 0) * 100:.1f} % | "
            f"{(values['max_error'] or 0) * 100:.1f} % | "
            f"{values['within_10']} |"
        )
    Path("docs/calibration_metrics_2026-12-13.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
