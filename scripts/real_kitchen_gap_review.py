"""Сформировать таблицу десяти оставшихся потребностей A и их влияние."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
    load_detail_registry,
)
from app.services.bazis_real_kitchen_gap_review import (
    build_gap_review,
)
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.pricing_policy import load_policy_from_sqlite


def render_markdown(review: dict) -> str:
    lines = [
        "# REAL-KITCHEN-02: оставшиеся потребности A — проверка и варианты",
        "",
        ("Все цены ниже — локальные варианты, а не подтверждённая закупка. "
        "Влияние на наличку рассчитано тем же `calculate_order`, что и смета."),
        "",
        "| Потребность | Проверенные источники | Вариант решения | Закупка Δ, ₽ | Наличка Δ, ₽ | Риск |",
        "|---|---|---|---:|---:|---|",
    ]
    for row in review["rows"]:
        options = row.get("options") or []
        checked = "<br>".join(row.get("checked_sources") or [])
        if not options:
            lines.append(
                f"| {row['item']} | {checked} | Нет локальной цены | — | — | "
                f"{row.get('note') or ''} |"
            )
            continue
        for index, option in enumerate(options):
            item = row["item"] if index == 0 else ""
            sources = checked if index == 0 else ""
            lines.append(
                f"| {item} | {sources} | {option['variant']}<br>"
                f"`{option['source']}` | "
                f"{option['purchase_delta_rub']:,.2f} | "
                f"{option['final_cash_delta_rub']:,.2f} | "
                f"{option.get('risk') or ''} |"
            )
    upper = review["upper_bound_scenario"]
    lines += [
        "",
        "## Верхний диагностический сценарий",
        "",
        ("A (включая альтернативные замены и кромку) + первый локальный вариант "
        "каждой потребности; розетка исключена, ящики оставлены Tandem."),
        "",
        f"- дополнительная закупка: **{upper['purchase_delta_rub']:,.2f} ₽**;",
        f"- влияние на наличку: **{upper['final_cash_delta_rub']:,.2f} ₽**;",
        f"- влияние на безнал: **{upper['final_noncash_delta_rub']:,.2f} ₽**.",
        "",
        "Это верхняя оценка, а не подтверждённая спецификация.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "furniture.db")
    parser.add_argument(
        "--out-dir", type=Path,
        default=ROOT / "docs" / "bazis" / "real_kitchen_02",
    )
    args = parser.parse_args()
    registry = load_detail_registry()
    catalog = load_project_catalog(args.db)
    policy = load_policy_from_sqlite(args.db)
    identities = build_material_identities(catalog)
    estimate = estimate_contour_a(
        catalog, policy, registry=registry,
        matches=identities["matches"],
    )
    review = build_gap_review(estimate, policy, registry)
    review["A_purchase_known"] = estimate["financial"]["purchase_known"]
    review["A_final_cash"] = estimate["financial"]["final_cash"]
    review["A_final_noncash"] = estimate["financial"]["final_noncash"]
    json_path = args.out_dir / "MISSING_DATA_IMPACT_2026-12-15.json"
    md_path = args.out_dir / "MISSING_DATA_IMPACT_2026-12-15.md"
    json_path.write_text(
        json.dumps(review, ensure_ascii=False, indent=1), encoding="utf-8",
    )
    md_path.write_text(render_markdown(review), encoding="utf-8")
    print(json.dumps({
        "gaps": len(review["rows"]),
        "upper_bound_purchase": review["A_purchase_known"]
        + review["upper_bound_scenario"]["purchase_delta_rub"],
        "upper_bound_final_cash": review["A_final_cash"]
        + review["upper_bound_scenario"]["final_cash_delta_rub"],
        "json": str(json_path),
        "md": str(md_path),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
