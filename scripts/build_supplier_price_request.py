"""Запрос поставщику по missing-позициям трёх реальных проектов.

Скрипт не выдумывает подтверждённые цены: он собирает количества из
альтернативного расчёта и справочные ориентиры, чтобы менеджер мог
получить счёт/подтверждение поставщика.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_working_library import LIBRARY_ALTERNATIVE_MATERIALS


def _clean(value: str) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())


def main() -> int:
    source = (
        ROOT / "docs/bazis/working_library"
        / "REAL_ALTERNATIVE_ESTIMATE_2026-12-16.json"
    )
    report = json.loads(source.read_text(encoding="utf-8"))
    evidence = {
        row["source_name"]: row
        for row in LIBRARY_ALTERNATIVE_MATERIALS
    }
    projects = [row["project_id"] for row in report["rows"]]
    quantities: dict[str, dict[str, float]] = defaultdict(
        lambda: {project: 0.0 for project in projects}
    )
    meta: dict[str, dict] = {}
    for row in report["rows"]:
        project = row["project_id"]
        for line in row["alternative_lines"]:
            key = str(line["source"])
            quantities[key][project] += float(line["quantity"] or 0)
            meta[key] = line
    rows = []
    for source_name in sorted(quantities):
        info = evidence.get(source_name) or {}
        line = meta[source_name]
        rows.append({
            "source": _clean(source_name),
            "article": info.get("article") or line.get("article") or "",
            "unit": line.get("unit") or "",
            "REAL-01": round(quantities[source_name]["REAL-01"], 4),
            "REAL-02": round(quantities[source_name]["REAL-02"], 4),
            "REAL-03": round(quantities[source_name]["REAL-03"], 4),
            "reference_unit_price": info.get("unit_price"),
            "reference_evidence": _clean(info.get("evidence") or ""),
            "supplier_article": "",
            "supplier_unit_price": "",
            "supplier_invoice": "",
            "confirmation_status": "требуется счёт/подтверждение поставщика",
        })
    target_json = (
        ROOT / "docs/bazis/working_library"
        / "SUPPLIER_PRICE_REQUEST_2026-12-16.json"
    )
    target_csv = target_json.with_suffix(".csv")
    target_md = target_json.with_suffix(".md")
    target_json.write_text(
        json.dumps({"rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    fieldnames = list(rows[0]) if rows else []
    with target_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        "# Запрос цен поставщику по missing-позициям",
        "",
        "Дата: 2026-12-16. Проекты анонимизированы (REAL-01…03).",
        "Справочные цены — только ориентир из архива/справочника БАЗИС,",
        "не подтверждение поставщика. Заполните колонки supplier_*",
        "по счёту и повторите расчёт; до этого КП остаётся заблокированным.",
        "После заполнения: `python scripts/real_supplier_estimate.py`",
        "или `--prices <файл.csv>` — отчёт будет в",
        "`REAL_SUPPLIER_ESTIMATE_2026-12-16.json`.",
        "",
        "| Позиция | Артикул | Ед. | REAL-01 | REAL-02 | REAL-03 | Справочная цена | Доказательство |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['source']} | {row['article']} | {row['unit']} | "
            f"{row['REAL-01']:g} | {row['REAL-02']:g} | "
            f"{row['REAL-03']:g} | "
            f"{row['reference_unit_price'] if row['reference_unit_price'] is not None else '—'} | "
            f"{row['reference_evidence']} |"
        )
    target_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"rows={len(rows)} -> {target_csv.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
