"""Диагностика точности: A (финансы), B (конструктив), C (полный конвейер)."""

from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path


def _load(name: str):
    path = Path("temp") / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _rel(actual: float, reference: float) -> float | None:
    if not reference:
        return None
    return abs(actual - reference) / reference


def _mean(values: list[float]) -> float | None:
    return round(statistics.mean(values), 4) if values else None


def _max(values: list[float]) -> float | None:
    return round(max(values), 4) if values else None


def main() -> int:
    cost = _load("reconstruction_cost.json")
    supplement = _load("reconstruction_supplement.json")
    core = _load("core_acceptance.json")
    semi = _load("semi_auto_design.json")
    calibration = _load("calibration_metrics.json")
    sup = {
        (row.get("project"), row.get("sheet")): row
        for row in supplement.get("completed") or []
    }
    records = list(cost.get("accepted") or []) + list(cost.get("rejected") or [])
    rows: list[dict] = []
    project_map: dict[str, str] = {}
    a_errors: list[float] = []
    c_errors: list[float] = []
    spec_errors: list[float] = []
    financial_gap = 0.0
    metric_impact = {
        "ldsp_sheets": 0.0,
        "edge_m": 0.0,
        "hdf_sheets": 0.0,
        "hinges": 0.0,
        "drawer_systems": 0.0,
    }
    metric_projects = {key: 0 for key in metric_impact}
    for index, record in enumerate(records, start=1):
        key = (record.get("project"), record.get("sheet"))
        project_id = f"P{index:02d}"
        project_map[project_id] = str(record.get("project") or "")
        extra = sup.get(key) or {}
        components = (record.get("estimate") or {}).get("components") or {}
        quantities = (record.get("manager") or {}).get("quantities") or {}
        actual = float(record.get("manager_total_cost") or 0)
        spec = float(extra.get("manager_cost") or (record.get("manager") or {}).get("cost") or 0)
        full = extra.get("full_cost")
        mode_c = float(full) if full is not None else None
        a_error = _rel(spec, actual) if actual else None
        c_error = _rel(mode_c, actual) if actual and mode_c is not None else None
        spec_error = _rel(mode_c, spec) if mode_c is not None and spec else None
        if a_error is not None:
            a_errors.append(a_error)
        if c_error is not None:
            c_errors.append(c_error)
        if spec_error is not None:
            spec_errors.append(spec_error)
        if actual and spec:
            financial_gap += abs(actual - spec)
        unit = {
            "ldsp_sheets": (components.get("ldsp_cost") or 0) / max(1, components.get("ldsp_sheets") or 1),
            "edge_m": (components.get("edge_cost") or 0) / max(1, components.get("edge_m") or 1),
            "hdf_sheets": (components.get("hdf_cost") or 0) / max(1, components.get("hdf_sheets") or 1),
            "hinges": (components.get("hinge_cost") or 0) / max(1, components.get("hinges") or 1),
            "drawer_systems": (components.get("drawer_cost") or 0) / max(1, components.get("drawer_systems") or 1),
        }
        q_map = {
            "ldsp_sheets": quantities.get("ldsp"),
            "edge_m": quantities.get("edge"),
            "hdf_sheets": quantities.get("hdf"),
            "hinges": quantities.get("hinges"),
            "drawer_systems": quantities.get("drawers"),
        }
        for metric, derived_value in (
            ("ldsp_sheets", components.get("ldsp_sheets")),
            ("edge_m", components.get("edge_m")),
            ("hdf_sheets", components.get("hdf_sheets")),
            ("hinges", components.get("hinges")),
            ("drawer_systems", components.get("drawer_systems")),
        ):
            manager_value = q_map[metric]
            if manager_value is None or derived_value is None:
                continue
            impact = abs(float(manager_value) - float(derived_value)) * float(unit[metric] or 0)
            metric_impact[metric] += impact
            metric_projects[metric] += 1
        if actual == 0:
            cause = "нет эталонной себестоимости"
        elif extra.get("ldsp_ratio") is not None and float(extra["ldsp_ratio"]) < 0.7:
            cause = "физически несогласованный LDSP"
        elif actual and spec and abs(actual - spec) / actual > 0.2:
            cause = "цена/состав прайса: наша оценка спецификации далека от факта"
        elif c_error is not None and c_error > 0.1:
            cause = "неполный/неверный состав реконструкции"
        else:
            cause = "в пределах 10 %"
        rows.append(
            {
                "project_id": project_id,
                "actual_cost": round(actual, 2),
                "mode_a_cost": round(spec, 2),
                "mode_b_cost": "",
                "mode_c_cost": round(mode_c, 2) if mode_c is not None else "",
                "abs_error_c_rub": round(abs(mode_c - actual), 2) if mode_c is not None and actual else "",
                "rel_error_c": round(c_error, 4) if c_error is not None else "",
                "rel_error_a": round(a_error, 4) if a_error is not None else "",
                "rel_error_c_vs_spec": round(spec_error, 4) if spec_error is not None else "",
                "ldsp_error": (round(float(quantities.get("ldsp") or 0) - float(components.get("ldsp_sheets") or 0), 2) if quantities.get("ldsp") is not None else ""),
                "edge_error": (round(float(quantities.get("edge") or 0) - float(components.get("edge_m") or 0), 2) if quantities.get("edge") is not None else ""),
                "hdf_error": (round(float(quantities.get("hdf") or 0) - float(components.get("hdf_sheets") or 0), 2) if quantities.get("hdf") is not None else ""),
                "hinge_error": (round(float(quantities.get("hinges") or 0) - float(components.get("hinges") or 0), 2) if quantities.get("hinges") is not None else ""),
                "drawer_error": (round(float(quantities.get("drawers") or 0) - float(components.get("drawer_systems") or 0), 2) if quantities.get("drawers") is not None else ""),
                "root_cause": cause,
                "has_actual": bool(actual),
                "has_mode_b": False,
                "has_mode_c": mode_c is not None,
            }
        )
    Path("docs/diagnostics").mkdir(parents=True, exist_ok=True)
    with Path("docs/diagnostics/PROJECT_COMPARISON.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    results = {
        "projects": len(rows),
        "with_actual_cost": sum(1 for row in rows if row["has_actual"]),
        "with_mode_c": sum(1 for row in rows if row["has_mode_c"]),
        "with_mode_b": 0,
        "mode_a_vs_actual": {
            "count": len(a_errors),
            "mean": _mean(a_errors),
            "max": _max(a_errors),
            "within_10": sum(1 for value in a_errors if value <= 0.10),
        },
        "mode_c_vs_actual": {
            "count": len(c_errors),
            "mean": _mean(c_errors),
            "max": _max(c_errors),
            "within_10": sum(1 for value in c_errors if value <= 0.10),
        },
        "mode_c_vs_spec": {
            "count": len(spec_errors),
            "mean": _mean(spec_errors),
            "max": _max(spec_errors),
            "within_10": sum(1 for value in spec_errors if value <= 0.10),
        },
        "financial_gap_rub": round(financial_gap, 2),
        "metric_impact_rub": {key: round(value, 2) for key, value in metric_impact.items()},
        "metric_projects": metric_projects,
        "calibration": calibration.get("metrics") or {},
        "mode_b_design": core,
        "mode_c_design": semi,
    }
    Path("docs/diagnostics/results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    Path("temp/diagnostics_project_map.json").write_text(
        json.dumps(project_map, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: results[k] for k in ("projects", "with_actual_cost", "with_mode_c", "mode_a_vs_actual", "mode_c_vs_actual", "mode_c_vs_spec", "financial_gap_rub", "metric_impact_rub")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
