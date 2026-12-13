"""Исполняемая приёмка: проверяет факты, а не текст отчёта.

Критерии (ничего не подгоняется):

1. Контроль парсера ПРО100 — 51/47, 6748/6402, площади до 1e-6.
2. Себестоимость на независимом holdout — среднее ≤5 %, максимум ≤10 %.
3. Ценовая политика на когорте стандартной формулы — среднее ≤5 %, максимум ≤10 %.
4. Распознавание дверей — оба листа должны быть одновременно `reliable` и
   совпадать с эталоном; иначе автоматический расчёт не принимается.
5. Сквозная стоимость из деталировки — среднее ≤5 %, максимум ≤10 %.

Код возврата: 0 — приёмка пройдена; 2 — не пройдена (есть блокеры);
1 — не хватает артефактов.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\acceptance_check.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

TARGET_MEAN = 0.05
TARGET_MAX = 0.10


def _load(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _stat(payload: dict[str, Any] | None, key: str = "mean") -> float | None:
    if not payload:
        return None
    value = payload.get(key)
    return float(value) if isinstance(value, (int, float)) else None


def evaluate(data: dict[str, Any]) -> dict[str, Any]:
    """Проверить критерии по собранным артефактам."""
    checks: list[dict[str, Any]] = []

    reference = data.get("reference_dataset") or {}
    reference_ok = int(reference.get("total") or 0) >= 20 and all(
        int(reference.get(level) or 0) > 0 for level in ("level_A", "level_B", "level_C")
    )
    checks.append(
        {
            "id": "reference_dataset",
            "title": "Расширенный эталонный датасет (≥20, три уровня)",
            "ok": reference_ok,
            "details": reference,
            "blocker": None
            if reference_ok
            else "в эталонном датасете меньше 20 единиц или нет одного из уровней",
        }
    )

    templates = data.get("templates") or {}
    templates_ok = (
        int(templates.get("templates") or 0) >= 15
        and int(templates.get("configurations") or 0) >= 45
        and not (templates.get("problems") or [])
    )
    checks.append(
        {
            "id": "templates_45",
            "title": "45 технологических конфигураций (3 × 15)",
            "ok": templates_ok,
            "details": {
                "templates": templates.get("templates"),
                "configurations": templates.get("configurations"),
                "problems": len(templates.get("problems") or []),
            },
            "blocker": None
            if templates_ok
            else "меньше 15 шаблонов/45 конфигураций или есть проблемы",
        }
    )

    template_cost = data.get("template_cost") or {}
    template_cost_ok = (
        int(template_cost.get("configurations") or 0) >= 45
        and not (template_cost.get("problems") or [])
    )
    checks.append(
        {
            "id": "templates_cost",
            "title": "Себестоимость 45 шаблонных конфигураций",
            "ok": template_cost_ok,
            "details": {
                "configurations": template_cost.get("configurations"),
                "problems": len(template_cost.get("problems") or []),
            },
            "blocker": None
            if template_cost_ok
            else "есть конфигурации без обязательных компонентов или с нулевой стоимостью",
        }
    )

    tech = data.get("technological") or {}
    tech_errors = [
        float(row["error"])
        for row in tech.get("products") or []
        if row.get("error") is not None
    ]
    tech_ok = (
        len(tech.get("products") or []) >= 5
        and not (tech.get("problems") or [])
        and bool(tech_errors)
        and statistics.fmean(tech_errors) <= TARGET_MEAN
        and max(tech_errors) <= TARGET_MAX
    )
    checks.append(
        {
            "id": "technological_reference",
            "title": "5 технологических эталонов, ошибка ≤5 %/10 %",
            "ok": tech_ok,
            "details": {
                "products": len(tech.get("products") or []),
                "mean": round(statistics.fmean(tech_errors), 4) if tech_errors else None,
                "max": round(max(tech_errors), 4) if tech_errors else None,
                "problems": len(tech.get("problems") or []),
            },
            "blocker": None
            if tech_ok
            else "технологические эталоны не укладываются в 5 %/10 %",
        }
    )

    comparable = data.get("reconstruction_comparable") or {}
    comparable_error = comparable.get("error") or {}
    comparable_mean = _stat(comparable_error)
    comparable_max = _stat(comparable_error, "max")
    comparable_ok = (
        int(comparable.get("count") or 0) >= 1
        and comparable_mean is not None
        and comparable_max is not None
        and comparable_mean <= TARGET_MEAN
        and comparable_max <= TARGET_MAX
    )
    checks.append(
        {
            "id": "reconstruction_comparable",
            "title": "Подтверждённые компоненты реального проекта",
            "ok": comparable_ok,
            "details": {
                "count": comparable.get("count"),
                "mean": comparable_mean,
                "max": comparable_max,
            },
            "blocker": None
            if comparable_ok
            else "сопоставимые компоненты реального проекта вне 5 %/10 %",
        }
    )

    variants = data.get("variants") or {}
    variants_checks = variants.get("checks") or {}
    variants_ok = (
        int(variants_checks.get("count") or 0) == 3
        and bool(variants_checks.get("tiers"))
        and bool(variants_checks.get("distinct_materials"))
        and bool(variants_checks.get("prices_ordered"))
        and bool(variants_checks.get("can_issue_all"))
        and bool(variants_checks.get("no_missing_prices"))
    )
    checks.append(
        {
            "id": "commercial_variants",
            "title": "Три независимые комплектации",
            "ok": variants_ok,
            "details": variants_checks,
            "blocker": None
            if variants_ok
            else "Стандарт/Премиум/VIP не различаются материалами или ценами",
        }
    )

    semi_auto = data.get("semi_auto") or {}
    confirmed = semi_auto.get("confirmed") or {}
    semi_ok = (
        float(confirmed.get("error_to_C") or 100) <= 5.0
        and float(confirmed.get("seconds") or 999) <= 120.0
        and bool(confirmed.get("can_issue_kp"))
        and bool((semi_auto.get("targets") or {}).get("exports_ok"))
    )
    checks.append(
        {
            "id": "semi_auto_design",
            "title": "Полуавтоматический режим: подтверждение менеджера",
            "ok": semi_ok,
            "details": {
                "cost_error_to_C": confirmed.get("error_to_C"),
                "seconds": confirmed.get("seconds"),
                "can_issue_kp": confirmed.get("can_issue_kp"),
            },
            "blocker": None
            if semi_ok
            else "После подтверждения ошибка к C >5 %, время >120 с или КП заблокировано",
        }
    )

    nesting = data.get("nesting") or {}
    nesting_ok = (
        set(nesting.get("algorithms") or [])
        == {"guillotine", "maxrects", "shelf", "skyline"}
        and len(nesting.get("projects") or []) >= 1
    )
    checks.append(
        {
            "id": "nesting_algorithms",
            "title": "Четыре алгоритма раскроя на одних данных",
            "ok": nesting_ok,
            "details": {"algorithms": nesting.get("algorithms"), "projects": len(nesting.get("projects") or [])},
            "blocker": None if nesting_ok else "Не все четыре алгоритма раскроя проверены",
        }
    )

    led = data.get("led") or {}
    led_ok = bool(led.get("ok")) and int(led.get("count") or 0) >= 7
    checks.append(
        {
            "id": "led_compatibility",
            "title": "Совместимость LED-ленты и БП",
            "ok": led_ok,
            "details": {"scenarios": led.get("count")},
            "blocker": None if led_ok else "Не все сценарии LED/БП проверены",
        }
    )

    mapping = data.get("dataset_mapping") or {}
    mapping_ok = int(mapping.get("projects") or 0) >= 51 and int(
        mapping.get("books") or 0
    ) >= 76 and int(mapping.get("matched") or 0) >= 30
    checks.append(
        {
            "id": "dataset_mapping",
            "title": "Сопоставление ПРО100 и Excel-книг",
            "ok": mapping_ok,
            "details": mapping,
            "blocker": None
            if mapping_ok
            else "Меньше 51 проекта или 30 подтверждённых пар ПРО100↔книга",
        }
    )

    standard = data.get("auto_standard") or {}
    standard_ok = (
        float(standard.get("error_to_C") or 100) <= 5.0
        and bool(standard.get("can_issue_kp"))
    )
    checks.append(
        {
            "id": "auto_standard_design",
            "title": "Автоматический состав в комплектации Стандарт",
            "ok": standard_ok,
            "details": {
                "cost_price": standard.get("cost_price"),
                "error_to_C": standard.get("error_to_C"),
                "can_issue_kp": standard.get("can_issue_kp"),
            },
            "blocker": None
            if standard_ok
            else "Стандарт: ошибка к C >5 % или КП заблокировано",
        }
    )

    performance = data.get("performance") or {}
    performance_ok = (
        bool(performance.get("median_ok")) and int(performance.get("count") or 0) >= 5
    )
    checks.append(
        {
            "id": "processing_time",
            "title": "Время автоматической обработки и доля вмешательства",
            "ok": performance_ok,
            "details": {
                "median_seconds": performance.get("median_seconds"),
                "max_seconds": performance.get("max_seconds"),
                "target_seconds": performance.get("target_seconds"),
                "manager_share": (performance.get("manager_intervention") or {}).get("share"),
            },
            "blocker": None
            if performance_ok
            else "Медиана обработки >120 с или нет измерений",
        }
    )

    full_supplement = data.get("reconstruction_supplement") or {}
    full_gate = full_supplement.get("coverage_filtered") or {}
    full_ok = (
        int(full_gate.get("count") or 0) >= 5
        and float(full_gate.get("mean_error") or 1) <= 0.05
        and float(full_gate.get("max_error") or 1) <= 0.10
    )
    checks.append(
        {
            "id": "reconstruction_full_supplement",
            "title": "Полная стоимость после дополнения менеджером",
            "ok": full_ok,
            "details": full_gate,
            "blocker": None
            if full_ok
            else "После дополнения средняя >5 %, максимум >10 % или меньше 5 проектов",
        }
    )

    artifacts = data.get("artifacts") or {}
    artifacts_ok = bool(artifacts.get("fresh")) and bool(artifacts.get("commit"))
    checks.append(
        {
            "id": "artifacts_fresh",
            "title": "Актуальность артефактов испытаний",
            "ok": artifacts_ok,
            "details": {
                "commit": artifacts.get("commit"),
                "generated_at": artifacts.get("generated_at"),
                "missing": artifacts.get("missing"),
            },
            "blocker": None
            if artifacts_ok
            else "Манифест артефактов отсутствует, устарел или неполный",
        }
    )

    library = data.get("module_library") or {}
    library_modules = library.get("modules") or []
    required_fields = {
        "id",
        "functional_type",
        "dimensions",
        "construction",
        "facades",
        "drawers",
        "source",
        "confirmed",
        "assumptions",
        "status",
        "template_version",
        "rules",
        "parts",
        "relations",
    }
    reconstructed_entries = [
        item for item in library_modules if str(item.get("id", "")).startswith("rec:")
    ]
    library_ok = (
        int(library.get("count") or 0) >= 46
        and int(library.get("confirmed") or 0) >= 10
        and int(library.get("reconstructed") or 0) >= 15
        and all(required_fields.issubset(item) for item in library_modules)
        and all(
            item.get("source_project") and item.get("source_version")
            for item in reconstructed_entries
        )
    )
    checks.append(
        {
            "id": "module_library",
            "title": "Библиотека модулей",
            "ok": library_ok,
            "details": {
                "count": library.get("count"),
                "confirmed": library.get("confirmed"),
                "reconstructed": library.get("reconstructed"),
            },
            "blocker": None
            if library_ok
            else "Библиотека модулей неполная или не содержит подтверждённых",
        }
    )

    parser = data.get("parser") or {}
    checks.append(
        {
            "id": "parser_control",
            "title": "Контроль парсера ПРО100",
            "ok": bool(parser.get("ok")),
            "details": {
                "pieces": parser.get("pieces"),
                "area_m2": parser.get("area_m2"),
                "unique_pieces": parser.get("unique_pieces"),
                "unique_area_m2": parser.get("unique_area_m2"),
            },
            "blocker": None if parser.get("ok") else "контроль парсера не сошёлся",
        }
    )

    holdout = (data.get("pricing") or {}).get("holdout") or {}
    cost = holdout.get("cost_error") or {}
    cost_mean = _stat(cost)
    cost_max = _stat(cost, "max")
    cost_count = int(cost.get("count") or 0)
    cost_ok = (
        cost_count > 0
        and cost_mean is not None
        and cost_max is not None
        and cost_mean <= TARGET_MEAN
        and cost_max <= TARGET_MAX
    )
    checks.append(
        {
            "id": "cost_price_holdout",
            "title": "Себестоимость на независимом holdout",
            "ok": cost_ok,
            "details": {
                "sheets": cost_count,
                "mean": cost_mean,
                "max": cost_max,
            },
            "blocker": None
            if cost_ok
            else "себестоимость на holdout вне допуска 5 %/10 % или выборка пуста",
        }
    )

    cohort = (data.get("pricing") or {}).get("cohort") or {}
    cohort_mean = _stat(cohort)
    cohort_max = _stat(cohort, "max")
    cohort_count = int(cohort.get("count") or 0)
    cohort_ok = (
        cohort_count > 0
        and cohort_mean is not None
        and cohort_max is not None
        and cohort_mean <= TARGET_MEAN
        and cohort_max <= TARGET_MAX
    )
    checks.append(
        {
            "id": "policy_cohort",
            "title": "Ценовая политика на когорте стандартной формулы",
            "ok": cohort_ok,
            "details": {
                "sheets": cohort_count,
                "mean": cohort_mean,
                "max": cohort_max,
            },
            "blocker": None
            if cohort_ok
            else "цена-политика вне допуска 5 %/10 % на сопоставимой когорте",
        }
    )

    recognition = data.get("recognition") or []
    recognises_ok = bool(recognition) and all(
        case.get("reliable") is True and case.get("consensus_ok") is True
        for case in recognition
    )
    checks.append(
        {
            "id": "recognition_doors",
            "title": "Двери на реальном распознавании",
            "ok": recognises_ok,
            "details": [
                {
                    "page": case.get("page"),
                    "consensus_doors": case.get("consensus_doors"),
                    "truth_doors": case.get("truth_doors"),
                    "reliable": case.get("reliable"),
                    "consensus_ok": case.get("consensus_ok"),
                }
                for case in recognition
            ],
            "blocker": None
            if recognises_ok
            else "двери не подтверждены одновременно надёжным согласием и эталоном",
        }
    )

    design = data.get("design") or {}
    design_cash = design.get("cash_error") or {}
    design_mean = _stat(design_cash)
    design_max = _stat(design_cash, "max")
    design_ok = (
        design_mean is not None
        and design_max is not None
        and design_mean <= TARGET_MEAN
        and design_max <= TARGET_MAX
    )
    checks.append(
        {
            "id": "end_to_end_design",
            "title": "Сквозная цена дизайн-проекта",
            "ok": design_ok,
            "details": {
                "manager_variants": design.get("manager_variants"),
                "mean": design_mean,
                "max": design_max,
            },
            "blocker": None
            if design_ok
            else "сквозная цена дизайн-проекта вне допуска 5 %/10 %",
        }
    )

    reconstruction = data.get("reconstruction") or {}
    rec_error = reconstruction.get("error") or {}
    rec_mean = _stat(rec_error)
    rec_max = _stat(rec_error, "max")
    rec_accepted = int(reconstruction.get("accepted") or 0)
    rec_ok = (
        rec_accepted > 0
        and rec_mean is not None
        and rec_max is not None
        and rec_mean <= TARGET_MEAN
        and rec_max <= TARGET_MAX
    )
    checks.append(
        {
            "id": "reconstruction_cost",
            "title": "Сквозная стоимость из деталировки",
            "ok": rec_ok,
            "details": {
                "accepted": rec_accepted,
                "mean": rec_mean,
                "max": rec_max,
            },
            "blocker": None
            if rec_ok
            else "сквозная стоимость вне допуска 5 %/10 %",
        }
    )

    blockers = [check["blocker"] for check in checks if not check["ok"]]
    auto_blockers = {"recognition_doors", "end_to_end_design", "reconstruction_cost"}
    semi_excluded = auto_blockers | {"reconstruction_full_supplement"}
    semi_ok = not any(
        check["id"] not in semi_excluded and not check["ok"] for check in checks
    ) and bool((data.get("semi_auto") or {}).get("targets", {}).get("exports_ok"))
    auto_ok = not any(
        check["id"] != "semi_auto_design" and not check["ok"] for check in checks
    )
    return {
        "ok": not blockers,
        "checks": checks,
        "blockers": blockers,
        "modes": {
            "semi_auto": {
                "ok": semi_ok,
                "criteria": [
                    check["id"] for check in checks if check["id"] not in semi_excluded
                ],
            },
            "auto": {
                "ok": auto_ok,
                "criteria": sorted(auto_blockers),
            },
        },
        "targets": {"mean": TARGET_MEAN, "max": TARGET_MAX},
    }


def collect() -> dict[str, Any]:
    verify = _load(Path("temp") / "pro100_verify.json") or {}
    parser_checks = verify.get("checks") or {}
    parser = {
        "ok": bool(verify.get("ok")),
        "pieces": (parser_checks.get("pieces") or {}).get("actual"),
        "area_m2": (parser_checks.get("area_m2") or {}).get("actual"),
        "unique_pieces": (parser_checks.get("unique_pieces") or {}).get("actual"),
        "unique_area_m2": (parser_checks.get("unique_area_m2") or {}).get("actual"),
    }

    benchmark = _load(Path("docs") / "benchmark_current_2026-12-12.json") or {}
    pricing_public = _load(Path("docs") / "pricing_parity_summary.json") or {}
    standard = pricing_public.get("standard_formula_cohort") or {}
    pricing = {
        "holdout": benchmark.get("holdout") or {},
        "cohort": {
            "count": standard.get("sheets"),
            "mean": (standard.get("current_vs_historical") or {}).get("mean"),
            "max": (standard.get("current_vs_historical") or {}).get("max"),
        },
    }

    recognition = _load(Path("temp") / "vlm_repeatability.json") or []
    reconstruction = _load(Path("docs") / "reconstruction_cost_summary.json") or {}
    dataset = _load(Path("tests") / "fixtures" / "reference_dataset.json") or {}
    templates = _load(Path("temp") / "template_core.json") or {}
    template_cost = _load(Path("temp") / "template_cost.json") or {}
    technological = _load(Path("temp") / "technological_check.json") or {}
    variants = _load(Path("temp") / "variants_check.json") or {}
    semi_auto = _load(Path("temp") / "semi_auto_design.json") or {}
    nesting = _load(Path("temp") / "nesting_benchmark.json") or {}
    led = _load(Path("temp") / "led_compatibility.json") or {}
    auto_standard = _load(Path("temp") / "auto_standard.json") or {}
    performance = _load(Path("temp") / "performance.json") or {}
    reconstruction_supplement = (
        _load(Path("temp") / "reconstruction_supplement.json") or {}
    )
    artifacts = _load(Path("temp") / "artifacts_manifest.json") or {}
    module_library = _load(Path("docs") / "module_library_2026-12-13.json") or {}
    dataset_rows = _load(Path("temp") / "dataset_map.json") or []
    book_rows = _load(Path("temp") / "manager_workbooks.json") or []
    inventory = _load(Path("docs") / "dataset_inventory_summary.json") or {}
    inventory_books = (inventory.get("workbooks") or {}).get("count") or 0
    dataset_mapping = {
        "projects": len(_load(Path("temp") / "pro100_projects.json") or []),
        "books": int(inventory_books or len(book_rows)),
        "books_with_cost": len(book_rows),
        "sheets": sum(len(book.get("sheets") or []) for book in book_rows),
        "matched": sum(1 for row in dataset_rows if row.get("matched")),
        "train": (inventory.get("groups") or {}).get("train"),
        "holdout": (inventory.get("groups") or {}).get("holdout"),
    }
    design = _load(Path("temp") / "e2e_price_design.json") or {}
    return {
        "reference_dataset": {
            **(dataset.get("counts") or {}),
            "total": (dataset.get("counts") or {}).get("total"),
        },
        "templates": templates,
        "template_cost": template_cost,
        "technological": technological,
        "variants": variants,
        "semi_auto": semi_auto,
        "nesting": nesting,
        "led": led,
        "auto_standard": auto_standard,
        "performance": performance,
        "reconstruction_supplement": reconstruction_supplement,
        "artifacts": artifacts,
        "module_library": module_library,
        "dataset_mapping": dataset_mapping,
        "parser": parser,
        "pricing": pricing,
        "recognition": recognition,
        "design": {
            "manager_variants": design.get("manager_variants"),
            "cash_error": design.get("cash_error"),
        },
        "reconstruction": {
            "accepted": reconstruction.get("accepted"),
            "error": reconstruction.get("error"),
        },
        "reconstruction_comparable": {
            "count": reconstruction.get("comparable"),
            "error": reconstruction.get("comparable_error"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Исполняемая приёмка")
    parser.add_argument("--out", default="temp/acceptance_check.json")
    parser.add_argument("--mode", choices=("all", "auto", "semi"), default="all")
    args = parser.parse_args(argv)

    data = collect()
    report = evaluate(data)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"inputs": data, "verdict": report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.mode == "semi":
        return 0 if report["modes"]["semi_auto"]["ok"] else 2
    if args.mode == "auto":
        return 0 if report["modes"]["auto"]["ok"] else 2
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
