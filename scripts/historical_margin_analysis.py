"""Сравнение исторических смет при наценке 25/30/35% (без подгонки)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.cost_calc import calculate_cost

SCAN = ROOT / "docs" / "olga_coef_scan.json"
OUT = Path(r"C:\Users\Public\FurnitureCalculator\HISTORICAL_ANALYSIS")
OUT.mkdir(parents=True, exist_ok=True)


def pct(a: float, b: float) -> float:
    return (a - b) / b * 100 if b else 0.0


def stats(values: list[float]) -> dict:
    if not values:
        return {}
    return {
        "mean_abs_percent": round(sum(abs(v) for v in values) / len(values), 2),
        "mean_percent": round(sum(values) / len(values), 2),
        "max_abs_percent": round(max(abs(v) for v in values), 2),
        "within_5": sum(abs(v) <= 5 for v in values),
        "within_10": sum(abs(v) <= 10 for v in values),
        "n": len(values),
    }


def main() -> int:
    rows = json.loads(SCAN.read_text(encoding="utf-8"))
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        for item in row.get("rows", []):
            groups.setdefault((row["file"], item.get("sheet", "")), []).append(item)
    hist = []
    for index, ((file, sheet), items) in enumerate(groups.items(), start=1):
        d: dict[str, float] = {}
        totals: list[float] = []
        for x in items:
            try:
                value = float(x["value"])
            except (TypeError, ValueError):
                continue
            if x["key"] == "total1":
                totals.append(value)
            else:
                d[x["key"]] = value
        cost = d.get("cost", 0)
        cash = d.get("cash", 0)
        total1 = totals[0] if totals else 0
        total2 = totals[1] if len(totals) > 1 else total1
        if cost <= 0 or cash <= 0 or total1 <= 0:
            continue
        hist.append({
            "id": f"HIST-{index:03d}",
            "file": file,
            "sheet": sheet,
            "cost": cost,
            "manufacturing": d.get("manufacturing", 0),
            "install": d.get("install", 0),
            "measure": d.get("measure", 0),
            "design": d.get("design", 0),
            "other": d.get("other", 0),
            "base": total1,
            "profit": d.get("profit", 0),
            "total2": total2,
            "tech": d.get("tech", 0),
            "cash": cash,
            "noncash": d.get("noncash", 0),
        })

    scenarios = {}
    detail_rows = []
    for rate in (0.25, 0.30, 0.35):
        deviations = []
        deviations_rub = []
        noncash_dev = []
        profits = []
        for h in hist:
            result = calculate_cost(
                material_cost=h["base"],
                manufacturing_rate=0.0,
                installation_rate=0.0,
                design_rate=0.0,
                overhead_rate=0.0,
                measurement_fee=0.0,
                delivery_fee=0.0,
                delivery_fee_client=0.0,
                profit_rate=rate,
                tech_director_rate=0.015,
            )
            deviations.append(pct(result.furniture_cash, h["cash"]))
            deviations_rub.append(result.furniture_cash - h["cash"])
            if h["noncash"] > 0:
                noncash_dev.append(pct(result.final_noncash, h["noncash"]))
            profits.append(result.profit)
            detail_rows.append({
                "id": h["id"], "rate": rate, "base": round(h["base"], 2),
                "historical_cash": h["cash"], "calc_cash": result.furniture_cash,
                "deviation_percent": round(deviations[-1], 2),
                "calc_noncash": result.final_noncash, "profit": result.profit,
            })
        scenarios[f"{int(rate * 100)}"] = {
            **stats(deviations),
            "mean_abs_rub": round(sum(abs(v) for v in deviations_rub) / len(deviations_rub), 2),
            "mean_bias_rub": round(sum(deviations_rub) / len(deviations_rub), 2),
            "max_abs_rub": round(max(abs(v) for v in deviations_rub), 2),
            "within_5_percent": round(sum(abs(v) <= 5 for v in deviations) / len(deviations) * 100, 1),
            "within_10_percent": round(sum(abs(v) <= 10 for v in deviations) / len(deviations) * 100, 1),
            "mean_profit": round(sum(profits) / len(profits), 2),
            "noncash": stats(noncash_dev),
        }

    coeff = {}
    for field in ("manufacturing", "install", "design", "tech"):
        ratios = []
        for h in hist:
            if field == "manufacturing" and h["cost"] or field == "install" and h["cost"]:
                ratios.append(h[field] / h["cost"])
            elif field == "design" and h["manufacturing"]:
                ratios.append(h[field] / h["manufacturing"])
            elif field == "tech" and h["total2"]:
                ratios.append(h[field] / h["total2"])
        coeff[field] = {
            "mean": round(sum(ratios) / len(ratios), 4) if ratios else None,
            "min": round(min(ratios), 4) if ratios else None,
            "max": round(max(ratios), 4) if ratios else None,
            "n": len(ratios),
        }

    summary = {
        "projects": len({h["file"] for h in hist}),
        "sheets": len(hist),
        "source": "docs/olga_coef_scan.json",
        "method": "База до прибыли (total1) фиксирована; меняется только profit_rate; расчёт через calculate_cost",
        "scenarios": scenarios,
        "coefficients": coeff,
        "historical_rate": {
            "mean": round(sum(h["profit"] / h["base"] for h in hist) / len(hist), 4),
            "min": round(min(h["profit"] / h["base"] for h in hist), 4),
            "max": round(max(h["profit"] / h["base"] for h in hist), 4),
        },
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with (OUT / "scenarios.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(detail_rows[0]))
        writer.writeheader()
        writer.writerows(detail_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
