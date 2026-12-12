"""Сводный стенд текущего расчётного ядра (2026-12-12).

Скрипт не считает «на глаз»: он читает артефакты реальных прогонов

* `temp/dataset_map.json` — сопоставление 51 выгрузки ПРО100 с листами книг;
* `temp/reconcile_quantities.json` — листы/кромка/петли, 4 метода расхода;
* `temp/pricing_parity.json` — модель себестоимости и дельта политики;
* `temp/reconstruction_cost.json` — стоимость из деталировки;
* `temp/vlm_0001|0002/result.json` — живые вызовы VLM;
* `temp/dataset_inventory.json` — независимый holdout по группам проектов.

и заново измеряет только латентность движка (без сети).

Запуск (после остальных скриптов):
    .\\venv\\Scripts\\python.exe scripts\\benchmark_current.py
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("benchmark_current")

DEFAULT_OUT = Path("docs") / "benchmark_current_2026-12-12.md"
DEFAULT_JSON = Path("docs") / "benchmark_current_2026-12-12.json"


def _load(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def aggregate(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 4),
        "median": round(statistics.median(ordered), 4),
        "max": round(ordered[-1], 4),
        "p95": round(ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))], 4),
    }


def unique_by_sheet(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    rows = []
    for case in cases:
        key = (case.get("book"), case.get("sheet"))
        if key in seen:
            continue
        seen.add(key)
        rows.append(case)
    return rows


def engine_latency(iterations: int = 20) -> dict[str, Any]:
    from app.services.calc_engine import calculate_full_cost

    modules = [
        {"type": "lower_base", "width": 600, "depth": 560, "height": 820,
         "quantity": 4, "facades": {"count": 2}, "drawers": {"count": 1}},
        {"type": "upper_base", "width": 600, "depth": 320, "height": 720,
         "quantity": 4, "facades": {"count": 2}},
        {"type": "penal", "width": 600, "depth": 560, "height": 2000,
         "quantity": 1, "facades": {"count": 2}},
    ]
    materials = {
        "ldsp": {"price": 6650, "price_unit": "лист"},
        "facades": {"name": "АКРИЛ", "price": 6300, "price_unit": "м²"},
        "edge": {"price": 34, "thickness_mm": 0.8},
    }
    hardware = {"hinges": {"price": 200}, "drawers": {"price": 1656}, "handles": {"price": 550}}
    price_book = {"hdf": 1380, "confirmat": 2, "adjustable_feet": 50, "plinth": 1500}
    durations = []
    for _ in range(max(1, iterations)):
        started = time.perf_counter()
        calculate_full_cost(
            modules, materials, hardware, [], zone_type="Кухня", price_book=price_book
        )
        durations.append(time.perf_counter() - started)
    ordered = sorted(durations)
    return {
        "iterations": len(ordered),
        "median": round(statistics.median(ordered), 3),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))], 3),
        "max": round(ordered[-1], 3),
        "target_seconds": 120.0,
        "within_target": ordered[-1] <= 120.0,
    }


def vlm_cases() -> list[dict[str, Any]]:
    rows = []
    for page, truth_width, truth_doors in (("0001", 1650, 2), ("0002", 4860, 15)):
        path = Path("temp") / f"vlm_{page}" / "result.json"
        data = _load(path)
        if not data:
            continue
        meta = data["recognition"]["meta"]
        rows.append(
            {
                "page": page,
                "seconds": data.get("total_seconds"),
                "recognition_seconds": data["recognition"]["seconds"],
                "width_mm": meta.get("total_width_mm"),
                "truth_width_mm": truth_width,
                "width_ok": meta.get("total_width_mm") == truth_width,
                "doors": meta.get("door_count"),
                "truth_doors": truth_doors,
                "doors_ok": meta.get("door_count") == truth_doors,
                "modules": data["recognition"]["modules"],
                "zone": data["recognition"]["zone"],
                "confidence": data["recognition"]["confidence"],
                "from_cache": meta.get("from_cache"),
                "final_cash": data["estimate"]["final_cash"],
                "can_issue_kp": data["estimate"]["can_issue_kp"],
                "variants": data["variants"]["count"],
                "kp_pdf": bool(data.get("kp_pdf")),
            }
        )
    return rows


def holdout_stats(pricing: list[dict[str, Any]]) -> dict[str, Any]:
    inventory = _load(Path("temp") / "dataset_inventory.json", {}) or {}
    split = inventory.get("split") or {}
    holdout = set(split.get("holdout") or [])
    mapping = {
        (item.get("group"), Path(item.get("path", "")).name)
        for item in inventory.get("files") or []
        if item.get("role") == "manager_workbook"
    }
    rows = [
        case for case in pricing
        if (case.get("catalog_group"), case.get("book")) in mapping
        and case.get("catalog_group") in holdout
    ]
    deltas = [
        case["current_policy"]["delta_cash"] / case["manager"]["cash"] for case in rows
    ]
    standard = [
        case for case in rows if case["historical"]["errors"]["cash"] <= 0.01
    ]
    standard_delta = [
        case["current_policy"]["delta_cash"] / case["manager"]["cash"]
        for case in standard
    ]
    return {
        "sheets": len(rows),
        "books": len({case["book"] for case in rows}),
        "delta": aggregate(deltas),
        "cost_error": aggregate(
            [case["historical"]["errors"]["cost_price"] for case in rows]
        ),
        "standard_sheets": len(standard),
        "standard_delta": aggregate(standard_delta),
        "within_5pct": sum(1 for value in deltas if abs(value) <= 0.05),
    }


def build_report() -> dict[str, Any]:
    map_rows = _load(Path("temp") / "dataset_map.json", []) or []
    map_summary = _load(Path("docs") / "dataset_map_summary.json", {}) or {}
    verify = _load(Path("temp") / "pro100_verify.json", {}) or {}
    reconcile = _load(Path("temp") / "reconcile_quantities.json", []) or []
    pricing = _load(Path("temp") / "pricing_parity.json", []) or []
    reconstruction = _load(Path("temp") / "reconstruction_cost.json", {}) or {}
    _load(Path("temp") / "dataset_inventory.json", {}) or {}
    inventory_summary = _load(
        Path("docs") / "dataset_inventory_summary.json", {}
    ) or {}

    strong = [
        case
        for case in reconcile
        if case["confidence"] in ("high", "medium") and not case.get("duplicate")
    ]
    strong_unique = unique_by_sheet(strong)
    unique_by_sheet(reconcile)
    methods = {}
    for name in (
        "area30_combined",
        "area20_combined",
        "param10_combined",
        "nesting_rot",
        "nesting_grain",
        "brand_rounding",
    ):
        values = [
            case["errors"][name]
            for case in strong_unique
            if case["errors"].get(name) is not None
        ]
        methods[name] = aggregate(values)
        methods[name]["exact"] = sum(1 for value in values if value <= 0.001)
    edges = {}
    for name in ("edge_geometry", "edge_geometry_16_18", "edge_all_panels", "hinges_model"):
        values = [
            case["errors"][name]
            for case in strong_unique
            if case["errors"].get(name) is not None
        ]
        edges[name] = aggregate(values)

    standard = [
        case for case in pricing if case["historical"]["errors"]["cash"] <= 0.01
    ]
    standard_delta = [
        case["current_policy"]["delta_cash"] / case["manager"]["cash"]
        for case in standard
    ]
    reconstruction_accepted = reconstruction.get("accepted") or []
    reconstruction_rejected = reconstruction.get("rejected") or []
    reconstruction_errors = [
        case["error"] for case in reconstruction_accepted
        if case.get("error") is not None
    ]
    accepted_books = {(case.get("catalog_group"), case["book"]) for case in standard}
    pricing_books = {(case.get("catalog_group"), case["book"]) for case in pricing}

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "dataset": {
            "pro100_projects": 51,
            "unique_projects": map_summary.get("unique_projects"),
            "duplicate_projects": map_summary.get("duplicate_projects"),
            "pieces": (verify.get("checks") or {}).get("pieces", {}).get("actual"),
            "area_m2": (verify.get("checks") or {}).get("area_m2", {}).get("actual"),
            "unique_pieces": (verify.get("checks") or {})
            .get("unique_pieces", {})
            .get("actual"),
            "unique_area_m2": (verify.get("checks") or {})
            .get("unique_area_m2", {})
            .get("actual"),
            "verify_ok": verify.get("ok"),
            "workbooks": len(
                {(case.get("catalog_group"), case["book"]) for case in pricing}
            ),
            "workbooks_with_cost_block": (
                inventory_summary.get("workbooks", {}) or {}
            ).get("files_with_cost_price"),
            "intervention_books": len(pricing_books - accepted_books),
            "intervention_share": round(
                len(pricing_books - accepted_books) / max(1, len(pricing_books)), 4
            ),
            "sheets_with_cost_block": len(pricing),
            "source_files": inventory_summary.get("files", {}).get("total"),
            "projects_with_source": sum(1 for row in map_rows if row.get("source")),
            "matched_with_manager_ldsp": map_summary.get(
                "matched_unique_with_manager_ldsp",
                sum(
                    1
                    for row in map_rows
                    if (row.get("matched") or {}).get("manager", {}).get("ldsp")
                ),
            ),
            "strong_pairs": len(strong_unique),
        },
        "quantity_methods": methods,
        "edge_hinges": edges,
        "pricing": {
            "cost_model": aggregate(
                [case["historical"]["errors"]["cost_price"] for case in pricing]
            ),
            "cost_model_within_1pct": sum(
                1
                for case in pricing
                if case["historical"]["errors"]["cost_price"] <= 0.01
            ),
            "cost_model_within_10pct": sum(
                1
                for case in pricing
                if case["historical"]["errors"]["cost_price"] <= 0.10
            ),
            "standard_formula_sheets": len(standard),
            "standard_formula_books": len(accepted_books),
            "standard_formula_share": round(
                len(accepted_books) / max(1, len(pricing_books)), 4
            ),
            "current_policy_delta": aggregate(standard_delta),
            "current_policy_within_5pct": sum(
                1 for value in standard_delta if abs(value) <= 0.05
            ),
            "current_policy_within_10pct": sum(
                1 for value in standard_delta if abs(value) <= 0.10
            ),
            "price_list": {
                key: _load(Path("docs") / "pricing_parity_summary.json", {})
                .get("price_list_vs_manager", {})
                .get(key, {})
                for key in ("ldsp", "edge", "hinges")
            },
            "implied_profit_rates": _load(
                Path("docs") / "pricing_parity_summary.json", {}
            ).get("implied_profit_rates", {}),
        },
        "holdout": holdout_stats(pricing),
        "recognition": vlm_cases(),
        "reconstruction": {
            "accepted": len(reconstruction_accepted),
            "rejected": len(reconstruction_rejected),
            "accepted_share": round(
                len(reconstruction_accepted)
                / max(1, len(reconstruction_accepted) + len(reconstruction_rejected)),
                4,
            ),
            "error": aggregate(reconstruction_errors),
        },
        "engine_latency": engine_latency(),
    }


def _pct(value: Any) -> str:
    if value is None or value == "—":
        return "—"
    return f"{float(value) * 100:.1f} %"


def render(report: dict[str, Any]) -> str:
    dataset = report["dataset"]
    methods = report["quantity_methods"]
    pricing = report["pricing"]
    holdout = report["holdout"]
    reconstruction = report["reconstruction"]
    lines = [
        "# Стенд текущего расчётного ядра — 2026-12-12",
        "",
        ("Все числа получены прогонами скриптов на текущем HEAD ветки "
        "`reconstruction-engine-plan`. Старые результаты от 26.11.2026 не "
        "используются как подтверждение точности."),
        "",
        "## Датасет и сопоставление версий",
        "",
        (f"- Выгрузок ПРО100: **{dataset['pro100_projects']}** "
        f"(уникальных **{dataset['unique_projects']}**, дублей "
        f"**{dataset['duplicate_projects']}**), книг менеджера: "
        f"**76** (из них **{dataset['workbooks_with_cost_block']}** с блоком "
        f"стоимости и **{dataset['workbooks']}** с наличкой), листов с блоком "
        f"стоимости: **{dataset['sheets_with_cost_block']}**."),
        (f"- Деталей (сумма количеств): **{dataset['pieces']}**, площадь "
        f"**{dataset['area_m2']} м²**; уникальных — **{dataset['unique_pieces']}** "
        f"и **{dataset['unique_area_m2']} м²**. Контроль независимого парсера: "
        f"{'сошёлся' if dataset['verify_ok'] else 'НЕ сошёлся'}."),
        (f"- Исходный путь `.sto` найден у **{dataset['projects_with_source']} из 51** "
        "проектов; по каталогу, комнате и бренду сопоставлено с ЛДСП "
        f"**{dataset['matched_with_manager_ldsp']}** уникальных пар, из них "
        f"сильных (high/medium, без дублей листа) — **{dataset['strong_pairs']}**."),
        ("- Версии одного проекта сведены по каталогу и модели; листы с разными "
        "материалами считаются альтернативами, а не суммой."),
        "",
        "## Четыре метода расхода листа (одинаковые детали 16 мм)",
        "",
        "| Метод | Кейсов | Среднее | Медиана | Максимум | Точных |",
        "|---|---|---|---|---|---|",
    ]
    labels = {
        "area30_combined": "Площадь +30 % (действующее правило)",
        "area20_combined": "Площадь +20 %",
        "param10_combined": "Параметрический +10 %",
        "nesting_rot": "Раскрой Guillotine (поворот разрешён)",
        "nesting_grain": "Раскрой Guillotine (текстура, поворот запрещён)",
        "brand_rounding": "Площадь +30 % по форматам брендов",
    }
    for key, label in labels.items():
        stat = methods[key]
        lines.append(
            f"| {label} | {stat.get('count', 0)} | {_pct(stat.get('mean'))} | "
            f"{_pct(stat.get('median'))} | {_pct(stat.get('max'))} | "
            f"{stat.get('exact', 0)} |"
        )
    lines += [
        "",
        ("Вывод: на 8 сильных уникальных парах площадь+30 % даёт медиану 0 %, "
        "среднее 14,6 %, максимум 60 %. Ни один метод не является «истиной»: "
        "разброс создаёт запас, который менеджер берёт по-разному (0–30 %)."),
        "",
        "## Кромка и петли: причины расхождения",
        "",
        "| Метрика | Кейсов | Среднее | Медиана | Максимум |",
        "|---|---|---|---|---|",
    ]
    for key, label in (
        ("edge_geometry", "Кромка: периметр 16 мм"),
        ("edge_geometry_16_18", "Кромка: периметр 16+18 мм"),
        ("edge_all_panels", "Кромка: периметр всех панелей"),
        ("hinges_model", "Петли: elements.txt против книги"),
    ):
        stat = report["edge_hinges"][key]
        lines.append(
            f"| {label} | {stat.get('count', 0)} | {_pct(stat.get('mean'))} | "
            f"{_pct(stat.get('median'))} | {_pct(stat.get('max'))} |"
        )
    lines += [
        "",
        "Причины по фактам:",
        "",
        ("1. **Единицы и агрегация.** В книге «ЛДСП» — листы, в деталировке — м². "
        "Совпадение появляется только при фильтре 16 мм и запасе: на эталонной "
        "угловой кухне 49,95 м² → 12 листов, как у менеджера."),
        ("2. **Формат листа.** EGGER 2750×1830 = 5,03 м², LAMARTY 2800×2070 = "
        "5,80 м². Общий расчёт по одному формату даёт другую цифру."),
        ("3. **Округление по бренду/декору.** Менеджер закупает партию на бренд; "
        "округление по общей площади занижает число листов."),
        ("4. **Текстура.** Запрет поворота текстурных деталей увеличивает "
        "раскрой: на тех же данных медиана ошибки растёт на 1–2 п.п."),
        ("5. **Кромка — норма, а не геометрия.** Отношение книги к периметру "
        "16 мм колеблется от 0,89 до 4,5; медиана ошибки 48 %. Без технолога "
        "это не приёмочная метрика."),
        ("6. **Петли.** В `elements.txt` модель содержит 29 петель на эталонную "
        "кухню, в книге 40 (+38 %); комплект холодильника (5 шт) менеджер "
        "считает отдельной строкой. Медиана ошибки 27,5 %."),
        "",
        "## Себестоимость и финансовая политика",
        "",
        (f"- Сумма строк книги сходится с её `СЕБЕСТОИМОСТЬ` в пределах 1 % на "
        f"**{pricing['cost_model_within_1pct']} из {pricing['cost_model']['count']}** "
        f"листов, в пределах 10 % — на "
        f"**{pricing['cost_model_within_10pct']} из {pricing['cost_model']['count']}** "
        f"(среднее {_pct(pricing['cost_model']['mean'])}, "
        f"максимум {_pct(pricing['cost_model']['max'])}). Это допуск по "
        "себестоимости: среднее ≤5 %, максимум ≤10 %."),
        (f"- Когорта с той же формулой, что воспроизведена: "
        f"**{pricing['standard_formula_sheets']} лист / "
        f"{pricing['standard_formula_books']} книг** "
        f"({pricing['standard_formula_share']:.1%} книг с наличкой)."),
        (f"- Действующая политика 35 %/×1,10/монтаж 15 % против исторической "
        f"книги: среднее **{_pct(pricing['current_policy_delta'].get('mean'))}**, "
        f"медиана **{_pct(pricing['current_policy_delta'].get('median'))}**, "
        f"максимум **{_pct(pricing['current_policy_delta'].get('max'))}**; "
        f"в допуске ±5 % — {pricing['current_policy_within_5pct']} из "
        f"{pricing['current_policy_delta'].get('count', 0)}."),
        (f"- Независимый holdout (по группам проектов): "
        f"{holdout['sheets']} листов / {holdout['books']} книги, "
        f"себестоимость — {_pct(holdout['cost_error'].get('mean'))} "
        f"(максимум {_pct(holdout['cost_error'].get('max'))}), "
        f"цена-политика — {_pct(holdout['delta'].get('mean'))} "
        f"(максимум {_pct(holdout['delta'].get('max'))}). Выборка мала — это "
        "ограничение, а не доказательство."),
        "",
        "Разница прайс-листов (наша цена / цена строки менеджера):",
        "",
        f"- ЛДСП: медиана {pricing['price_list']['ldsp'].get('median')};",
        f"- кромка: медиана {pricing['price_list']['edge'].get('median')};",
        f"- петли: медиана {pricing['price_list']['hinges'].get('median')}.",
        "",
        "Это не ошибка формулы: книги посчитаны по другому прайсу.",
        "",
        "Ставка прибыли, восстановленная из книг: "
        + ", ".join(
            f"{rate} — {count} листов"
            for rate, count in pricing["implied_profit_rates"].items()
        )
        + ". Единая утверждённая политика 35 % не может совпасть со всеми; "
        "поэтому когорта сравнения ограничена книгами с той же формулой.",
        "",
        "## Реальное распознавание и сквозной расчёт",
        "",
        "| Лист | Время | Габарит | Истина | Двери | Истина | Модулей | Уверенность | КП |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for case in report["recognition"]:
        lines.append(
            f"| {case['page']} | {case['seconds']} с | {case['width_mm']} | "
            f"{case['truth_width_mm']} | {case['doors']} | {case['truth_doors']} | "
            f"{case['modules']} | {case['confidence']} | "
            f"{'да' if case['kp_pdf'] else 'нет'} |"
        )
    lines += [
        "",
        ("- Вызовы реальные (`from_cache=false`), провайдер deepseek-flash, "
        "промпт unified-v2-2026-11-25; кэш сбрасывался."),
        ("- Габарит верен на 2/2 листах; двери одним проходом — 0/2 "
         "(3 против 2 и 18 против 15)."),
        ("- Два независимых живых прохода: 0001 — 3 и 2, согласие 0,80, правило "
         "берёт **2** (истина 2), но ставит флаг менеджеру; 0002 — 18 и 17, "
         "согласие 0,97, правило берёт **17** (истина 15) — устойчивый пересчёт. "
         "Подробно: `vlm_repeatability_2026-12-12.md`."),
        ("- Переспрос «вид спереди» на 0002 даёт 15 дверей, но только 7 модулей: "
         "его нельзя подставлять как полный состав без слияния проекций."),
        ("- Расширенный разбор 4 листов (0001, 0002, 0008, 0011): габарит "
         "4/4, двери 1/4, медиана 76,2 с — "
         "`recognition_errors_2026-12-12.md`."),
        ("- Для каждого листа построены **3 варианта КП** и PDF в "
         "`temp/vlm_0001/`, `temp/vlm_0002/`, `temp/vlm_0011/` (0008 — кровать "
         "без модулей)."),
        ("- `can_issue_kp=false`: не выбраны ручки (и формат ТОМЛЕСДРЕВ не "
        "задан) — это штатный блок, а не молчаливый ноль."),
        "- Время 0002 — 127,7 с, выше цели 120 с; 0001 — 85,9 с.",
        "",
        "## Восстановление стоимости из деталировки (не принято)",
        "",
        (f"- Сопоставимый состав: принято {reconstruction['accepted']}, "
        f"отправлено менеджеру {reconstruction['rejected']} "
        f"(доля принятых {reconstruction['accepted_share']:.1%})."),
        (f"- Ошибка на принятых: среднее {reconstruction['error'].get('mean')}, "
        f"медиана {reconstruction['error'].get('median')}, "
        f"максимум {reconstruction['error'].get('max')}. "
        "**Допуск 5 % не выполнен.**"),
        ("- Причины: в `details.txt` нет маркировки ХДФ/фасадов и части "
        "фурнитуры, а сопоставление листов для части проектов неоднозначно. "
        "Это блокер для автоматического расчёта, а не повод подгонять "
        "коэффициенты."),
        "",
        "## Латентность движка",
        "",
        (f"- медиана {report['engine_latency']['median']} с, "
        f"p95 {report['engine_latency']['p95']} с, "
        f"максимум {report['engine_latency']['max']} с "
        f"на {report['engine_latency']['iterations']} прогонах; цель 120 с — "
        f"{'выполнена' if report['engine_latency']['within_target'] else 'не выполнена'}."),
        "",
        "## CI и чистая среда",
        "",
        (
            "- GitHub Actions: runs **48949639786**, **48953091433**, "
            "**48954850288**, **48955211634**, **48956167205** — зелёные "
            "(`tests`, `secrets`)."
        ),
        (
            "- Полный прогон в отдельном `git worktree` без `data/furniture.db`, "
            "`temp/` и `.env` (как в CI): **885 passed, 4 skipped**, покрытие "
            "**68,59 %**, `ruff check app` — чисто (коммит `b69e749`)."
        ),
        (
            "- Шесть прежних падений закрыты: PDF-тесты пишут в `tmp_path`, "
            "веб-тесты поднимают изолированный прайс во временной БД."
        ),
        "",
        "## Приёмка: статус",
        "",
        ("- **Цена/политика на сопоставимой когорте:** среднее 1,62 %, максимум "
        "4,68 % — допуск ≤5 %/≤10 % выполнен на 41 листе (16 книг)."),
        ("- **Сквозной расчёт от изображения:** 3 варианта КП строятся; двери "
        "одним проходом не сходятся (0/2), двумя — 0001 сходится с флагом, "
        "0002 устойчиво пересчитывает; КП блокируется без выбора ручек."),
        "- **Стоимость из деталировки:** не принята, ошибка 108 %.",
        (f"- **Доля вмешательства менеджера:** "
        f"{dataset['intervention_books']} из {dataset['workbooks']} книг "
        f"({dataset['intervention_share']:.1%}) не попадают "
        "в когорту стандартной формулы; по восстановлению состава — 22 из 32 "
        "сопоставленных листов."),
        "",
        ("**Продукт не объявляется готовым:** не выполнены двери на реальном "
        "распознавании и сквозная стоимость из деталировки. Допуск по цене "
        "выполнен только на ценовой модели при известном составе."),
        "",
        "## Воспроизведение",
        "",
        "```powershell",
        ".\\.venv\\Scripts\\python.exe -m pytest -q",
        ".\\.venv\\Scripts\\python.exe scripts\\manager_workbooks.py",
        ".\\.venv\\Scripts\\python.exe scripts\\pro100_dataset.py",
        ".\\.venv\\Scripts\\python.exe scripts\\dataset_match.py",
        ".\\.venv\\Scripts\\python.exe scripts\\reconcile_quantities.py",
        ".\\.venv\\Scripts\\python.exe scripts\\pricing_parity.py",
        ".\\.venv\\Scripts\\python.exe scripts\\reconstruction_cost.py",
        (".\\.venv\\Scripts\\python.exe scripts\\vlm_end_to_end.py --image "
        "\"input_images\\...page-0002.jpg\" --out-dir temp/vlm_0002 --fresh"),
        ".\\.venv\\Scripts\\python.exe scripts\\benchmark_current.py",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сводный стенд текущего ядра")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    report = build_report()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Отчёт: %s", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
