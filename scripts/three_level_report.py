"""Трёхуровневый отчёт: A — деталировка, B — цена, C — изображение.

Читает уже полученные артефакты и раскладывает ошибки по уровням, чтобы
ошибки распознавания не смешивались с ошибками расчётного ядра.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\three_level_report.py
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("three_level")

DOCS = Path("docs")
TEMP = Path("temp")


def _load(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


def level_a() -> dict[str, Any]:
    verify = _load(TEMP / "pro100_verify.json") or {}
    dataset = _load(Path("tests") / "fixtures" / "reference_dataset.json") or {}
    items = [item for item in dataset.get("items", []) if item["level"] == "A"]
    return {
        "items": len(items),
        "verify_ok": verify.get("ok"),
        "checks": verify.get("checks"),
    }


def level_b() -> dict[str, Any]:
    pricing = _load(DOCS / "pricing_parity_summary.json") or {}
    benchmark = _load(DOCS / "benchmark_current_2026-12-12.json") or {}
    standard = pricing.get("standard_formula_cohort") or {}
    return {
        "sheets": pricing.get("sheets"),
        "cost_model": pricing.get("cost_model"),
        "cost_model_within_1pct": pricing.get("cost_model_exact_within_1pct"),
        "standard_cohort": standard,
        "holdout": benchmark.get("holdout"),
    }


def level_c() -> dict[str, Any]:
    recognition = _load(TEMP / "recognition_errors.json") or {}
    methods = _load(DOCS / "recognition_methods_2026-12-12.json") or {}
    design = _load(TEMP / "e2e_price_design.json")
    return {
        "recognition": recognition.get("summary"),
        "methods": methods.get("summary"),
        "design_case": design,
    }


def _render_a(data: dict[str, Any]) -> str:
    checks = data.get("checks") or {}
    return "\n".join(
        [
            "# Уровень A — подтверждённые модули/деталировка → материалы",
            "",
            f"Единиц уровня A в эталонном датасете: **{data['items']}**.",
            "",
            f"Контроль парсера и площадей: **{'PASS' if data['verify_ok'] else 'FAIL'}**.",
            "",
            "| Показатель | Ожидание | Факт |",
            "|---|---|---|",
            *[
                f"| {key} | {value.get('expected')} | {value.get('actual')} |"
                for key, value in checks.items()
            ],
            "",
            ("Эталон A — выгрузки ПРО100 (человеческая деталировка), а не "
            "результат распознавания. Ошибка этого уровня — только расчёт "
            "площади/толщин."),
            "",
        ]
    )


def _render_b(data: dict[str, Any]) -> str:
    standard = data.get("standard_cohort") or {}
    policy = standard.get("current_vs_historical") or {}
    holdout = data.get("holdout") or {}
    return "\n".join(
        [
            "# Уровень B — подтверждённая деталировка → себестоимость → КП",
            "",
            f"Листов с наличкой: **{data['sheets']}**.",
            (f"Себестоимость сходится с книгой в пределах 1 %: "
            f"**{data['cost_model_within_1pct']} из {data['sheets']}**; "
            f"среднее {data['cost_model'].get('mean')}, максимум "
            f"{data['cost_model'].get('max')}."),
            "",
            (f"Когорта стандартной формулы: **{standard.get('sheets')} листов**; "
            f"действующая политика: среднее {policy.get('mean')}, "
            f"максимум {policy.get('max')}, в допуске 5 % — "
            f"{standard.get('within_5pct')}."),
            "",
            (f"Независимый holdout: {holdout.get('sheets')} листов / "
            f"{holdout.get('books')} книги, ошибка себестоимости "
            f"{(holdout.get('cost_error') or {}).get('mean')}, "
            f"цена-политика {(holdout.get('delta') or {}).get('max')}."),
            "",
            ("Ошибка уровня B — это точность цены при известном составе; "
            "распознавание здесь не участвует."),
            "",
        ]
    )


def _render_c(data: dict[str, Any]) -> str:
    recognition = data.get("recognition") or {}
    design = data.get("design_case") or {}
    lines = [
        "# Уровень C — изображение → распознавание → смета → 3 КП",
        "",
        (f"Листов: {recognition.get('pages')}; габарит точно "
        f"{recognition.get('width_exact')}, двери точно "
        f"{recognition.get('doors_exact')}; медиана времени "
        f"{recognition.get('median_seconds')} с, максимум "
        f"{recognition.get('max_seconds')} с."),
        "",
    ]
    if design:
        cash = design.get("cash_error") or {}
        lines += [
            (f"Дизайн-проект: наша наличка {design['our']['cash']:.2f} ₽; "
            f"вариантов книги {design.get('manager_variants')}; ошибка налички "
            f"среднее {cash.get('mean')}, максимум {cash.get('max')}."),
            "",
        ]
    lines += [
        ("Ошибка уровня C включает распознавание, реконструкцию и цену; "
        "именно она сравнивается с допуском 5 %/10 %."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Трёхуровневый отчёт")
    parser.add_argument("--out-dir", default=str(DOCS))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a, b, c = level_a(), level_b(), level_c()
    (out_dir / "level_a_2026-12-12.md").write_text(_render_a(a), encoding="utf-8")
    (out_dir / "level_b_2026-12-12.md").write_text(_render_b(b), encoding="utf-8")
    (out_dir / "level_c_2026-12-12.md").write_text(_render_c(c), encoding="utf-8")
    (out_dir / "three_level_testing_2026-12-12.json").write_text(
        json.dumps({"A": a, "B": b, "C": c}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Отчёты уровней A/B/C записаны в %s", out_dir)
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
