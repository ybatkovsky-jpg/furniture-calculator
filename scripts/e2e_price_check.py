"""Сквозная цена дизайн-проекта против книги менеджера.

Берёт результат `vlm_end_to_end` и книгу менеджера (по подстроке пути,
передаётся аргументом, в код не зашивается). Сравнивает себестоимость и
наличку с каждым листом книги: у одного проекта бывает несколько вариантов
материалов, поэтому показывается диапазон, а не «подогнанный» один лист.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\e2e_price_check.py ^
        --result temp/vlm_yusiti/result.json ^
        --book-contains "кухня размеры" --out docs/e2e_price_design_2026-12-12.md
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
from pathlib import Path
from typing import Any

logger = logging.getLogger("e2e_price")

DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build(result: dict[str, Any], book_contains: str) -> dict[str, Any]:
    books = _load(DEFAULT_BOOKS)
    ours = result.get("estimate") or {}
    our_cost = float(ours.get("cost_price") or 0)
    our_cash = float(ours.get("final_cash") or 0)
    cases = []
    for book in books:
        if book_contains.casefold() not in book["path"].casefold():
            continue
        for sheet in book["sheets"]:
            totals = sheet.get("totals") or {}
            cost = totals.get("cost_price")
            cash = totals.get("cash")
            if not cost or not cash:
                continue
            cases.append(
                {
                    "sheet": sheet["sheet"],
                    "cost_price": cost,
                    "cash": cash,
                    "cost_error": round(abs(our_cost - cost) / cost, 4),
                    "cash_error": round(abs(our_cash - cash) / cash, 4),
                    "signed_cash_error": round((our_cash - cash) / cash, 4),
                }
            )
    costs = [case["cost_error"] for case in cases]
    cashes = [case["cash_error"] for case in cases]
    return {
        "case": "design_01",
        "our": {
            "cost_price": our_cost,
            "cash": our_cash,
            "seconds": result.get("total_seconds"),
            "cached": (result.get("recognition") or {}).get("meta", {}).get("from_cache"),
            "variants": (result.get("variants") or {}).get("count"),
            "can_issue_kp": ours.get("can_issue_kp"),
        },
        "manager_variants": len(cases),
        "cases": cases,
        "cost_error": {
            "mean": round(statistics.fmean(costs), 4) if costs else None,
            "median": round(statistics.median(costs), 4) if costs else None,
            "max": round(max(costs), 4) if costs else None,
        },
        "cash_error": {
            "mean": round(statistics.fmean(cashes), 4) if cashes else None,
            "median": round(statistics.median(cashes), 4) if cashes else None,
            "max": round(max(cashes), 4) if cashes else None,
        },
        "note": (
            "Книга содержит несколько вариантов материалов; сравнение идёт с "
            "каждым, поэтому показывается диапазон. Это не подгонка под один "
            "лист."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Сквозная цена дизайн-проекта — 2026-12-12",
        "",
        (f"Кейс **{report['case']}**: изображение → VLM → смета → 3 КП. "
        f"Время {report['our']['seconds']} с, вариантов КП "
        f"{report['our']['variants']}."
        + (" Распознавание из кэша — время не показательно." if report["our"].get("cached") else "")),
        "",
        (f"Наша себестоимость **{report['our']['cost_price']:.2f} ₽**, "
        f"наличка **{report['our']['cash']:.2f} ₽**. "
        f"В книге менеджера вариантов: **{report['manager_variants']}**."),
        "",
        "| Лист книги | Себестоимость | Наличка | Ошибка себестоимости | Ошибка налички |",
        "|---|---|---|---|---|",
    ]
    for case in report["cases"]:
        lines.append(
            f"| {case['sheet']} | {case['cost_price']:.2f} | {case['cash']:.2f} | "
            f"{case['cost_error']:.1%} | {case['cash_error']:.1%} |"
        )
    cash = report["cash_error"]
    cost = report["cost_error"]
    lines += [
        "",
        (f"Ошибка себестоимости: среднее {cost['mean']:.1%}, медиана "
        f"{cost['median']:.1%}, максимум {cost['max']:.1%}."),
        (f"Ошибка налички: среднее {cash['mean']:.1%}, медиана "
        f"{cash['median']:.1%}, максимум {cash['max']:.1%}."),
        "",
        ("Это честная сквозная ошибка на одном независимом дизайн-проекте; "
        "допуск 5 %/10 % не выполняется."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сквозная цена дизайн-проекта")
    parser.add_argument("--result", required=True)
    parser.add_argument("--book-contains", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--json", default="temp/e2e_price_design.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = _load(Path(args.result))
    report = build(result, args.book_contains)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Отчёт: %s", out)
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
