"""Стенд приёмки: ошибки по кейсам, покрытие и латентность (P1/acceptance).

Скрипт НЕ выдумывает чисел. Он читает только реальные артефакты:

* `temp/manager_benchmark_out.json` — пары «деталировка ↔ расчёт менеджера»
  (локальный файл с именами клиентов; в Git не попадает). Из него считаются
  ошибки по листам ЛДСП, кромке, петлям, ящикам, себестоимости и наличке;
* `tests/fixtures/projects/*` + `tests/fixtures/expected/*` — разбор выгрузок
  ПРО100 (число деталей/панелей);
* латентность движка `calculate_full_cost` на типовом кухонном составе —
  это НЕ end-to-end распознавание: сеть/VLM не вызываются.

Если файла нет, раздел помечается «не измерено», а не заполняется оценкой.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\benchmark_readiness.py
    .\\venv\\Scripts\\python.exe scripts\\benchmark_readiness.py --manager-out temp\\manager_benchmark_out.json

Результаты: `docs/benchmark_readiness_2026-12-12.md` и `.json` (обезличенные).
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

logger = logging.getLogger("benchmark_readiness")

MANAGER_OUT = Path("temp") / "manager_benchmark_out.json"
FIXTURES = Path("tests") / "fixtures" / "projects"
EXPECTED = Path("tests") / "fixtures" / "expected"
REPORT_MD = Path("docs") / "benchmark_readiness_2026-12-12.md"
REPORT_JSON = Path("docs") / "benchmark_readiness_2026-12-12.json"

TARGET_MEAN = 0.05
TARGET_MAX = 0.10
LATENCY_TARGET_S = 120.0


def ape(actual: float, expected: float) -> float:
    """Абсолютная процентная ошибка. Нулевой эталон — ошибка данных."""
    if expected == 0:
        raise ValueError("Эталон равен нулю — сравнивать нечего")
    return abs(float(actual) - float(expected)) / abs(float(expected))


def aggregate(errors: list[float]) -> dict[str, float]:
    if not errors:
        return {"count": 0}
    ordered = sorted(errors)
    index = min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 4),
        "median": round(statistics.median(ordered), 4),
        "max": round(ordered[-1], 4),
        "p95": round(ordered[index], 4),
    }


def _get(mapping: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def manager_cases(path: Path) -> dict[str, Any]:
    """Ошибки по кейсам против расчёта менеджера (имена не сохраняются)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    system_cost_present = any(
        isinstance((row.get("system") or {}).get("cost"), dict) for row in data
    )
    for index, row in enumerate(data, start=1):
        manager = row.get("manager") or {}
        system = row.get("system") or {}
        manager_cost = manager.get("cost") or {}
        metrics: dict[str, float | None] = {
            "ldsp_sheets": _error(
                _get(system, "ldsp_sheets"), _get(manager, "ldsp_sheets")
            ),
            "edge_m": _error(_get(system, "edge_perimeter_m"), _get(manager, "edge_m")),
            "hinges": _error(
                _nested(system, "elements", "hinges"), _get(manager, "hinges")
            ),
            "drawers": _error(
                _nested(system, "elements", "drawers"), _get(manager, "drawers")
            ),
            "cost_price": _error(
                _nested(system, "cost", "cost_price"), _get(manager_cost, "cost_price")
            ),
            "cash": _error(_nested(system, "cost", "cash"), _get(manager_cost, "cash")),
        }
        cases.append(
            {
                "case": f"ref_case_{index:02d}",
                "metrics": metrics,
                "name_present": bool(row.get("name")),
            }
        )
    return {
        "source": "manager_benchmark_out.json (локальный, не в Git)",
        "cases": cases,
        "system_cost_present": system_cost_present,
        "note": (
            "Кромка по торцам и фурнитура в details.txt неполные, поэтому "
            "ошибки по кромке/фурнитуре — индикативные, не приёмочные. "
            + (
                ""
                if system_cost_present
                else "Блок цены в этом прогоне отсутствует — цена не измерялась."
            )
        ),
    }


def _error(actual: float | None, expected: float | None) -> float | None:
    if actual is None or expected is None or expected == 0:
        return None
    return round(ape(actual, expected), 4)


def _nested(mapping: dict[str, Any], *keys: str) -> float | None:
    current: Any = mapping
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return float(current) if isinstance(current, (int, float)) else None


def summarize_manager(cases: dict[str, Any]) -> dict[str, Any]:
    metrics = ("ldsp_sheets", "edge_m", "hinges", "drawers", "cost_price", "cash")
    summary: dict[str, Any] = {}
    for metric in metrics:
        errors = [
            row["metrics"][metric]
            for row in cases["cases"]
            if row["metrics"].get(metric) is not None
        ]
        summary[metric] = aggregate(errors)
        summary[metric]["abstained"] = len(cases["cases"]) - len(errors)
    material = [
        error
        for row in cases["cases"]
        for key in ("ldsp_sheets", "edge_m")
        if (error := row["metrics"].get(key)) is not None
    ]
    hardware = [
        error
        for row in cases["cases"]
        for key in ("hinges", "drawers")
        if (error := row["metrics"].get(key)) is not None
    ]
    price = [
        error
        for row in cases["cases"]
        for key in ("cost_price", "cash")
        if (error := row["metrics"].get(key)) is not None
    ]
    return {
        "cases": len(cases["cases"]),
        "by_metric": summary,
        "material": aggregate(material),
        "hardware": aggregate(hardware),
        "price": aggregate(price),
    }


def fixture_parse_cases(fixtures: Path, expected: Path) -> dict[str, Any]:
    from app.services.importing import parse_details_line

    rows = []
    for expected_file in sorted(expected.glob("*.json")):
        project = fixtures / expected_file.stem
        details = project / "details.txt"
        if not details.is_file():
            rows.append({"case": expected_file.stem, "status": "нет details.txt"})
            continue
        expected_data = json.loads(expected_file.read_text(encoding="utf-8"))
        parsed = [
            row
            for row in (
                parse_details_line(line)
                for line in details.read_text(encoding="utf-8").splitlines()
            )
            if row
        ]
        panels = sum(1 for row in parsed if row.get("is_panel"))
        rows.append(
            {
                "case": expected_file.stem,
                "status": "ok",
                "expected_details": expected_data.get("details_count"),
                "parsed_details": len(parsed),
                "expected_panels": expected_data.get("panels_count"),
                "parsed_panels": panels,
                "ok": (
                    expected_data.get("details_count") == len(parsed)
                    and expected_data.get("panels_count") == panels
                ),
            }
        )
    return {
        "cases": rows,
        "passed": sum(1 for row in rows if row.get("ok")),
        "total": len(rows),
    }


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
    price_book = {
        "hdf": 1380, "confirmat": 2, "adjustable_feet": 50, "plinth": 1500,
        "edge_mdf_1mm": 41, "countertop": 12320, "wall_mount": 120,
    }
    durations = []
    for _ in range(max(1, iterations)):
        started = perf_counter()
        calculate_full_cost(
            modules, materials, hardware, [], zone_type="Кухня", price_book=price_book
        )
        durations.append(perf_counter() - started)
    ordered = sorted(durations)
    return {
        "unit": "seconds",
        "engine_only": True,
        "note": "латентность расчётного движка без распознавания и сети",
        "iterations": len(ordered),
        "median": round(statistics.median(ordered), 3),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))], 3),
        "max": round(ordered[-1], 3),
        "target_seconds": LATENCY_TARGET_S,
        "within_target": ordered[-1] <= LATENCY_TARGET_S,
    }


def build_report(
    manager: dict[str, Any] | None,
    fixtures: dict[str, Any],
    latency: dict[str, Any],
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "generated_at": "2026-12-12",
        "fixtures": fixtures,
        "engine_latency": latency,
        "recognition": {
            "status": "не измерено",
            "reason": (
                "реальный VLM-прогон требует сети и платных вызовов; "
                "кэш эталонного альбома неполный"
            ),
        },
        "acceptance": {
            "target_mean": TARGET_MEAN,
            "target_max": TARGET_MAX,
            "eligible_cases": 0,
        },
    }
    if manager:
        summary = summarize_manager(manager)
        report["manager"] = {
            "source": manager["source"],
            "note": (
                manager["note"]
                + " Стенд собран 2026-11-26 (журнал AGENTS.md); текущий движок "
                "мог измениться — для приёмки нужен повторный прогон."
            ),
            **summary,
        }
        eligible = summary["price"].get("count", 0)
        report["acceptance"]["eligible_cases"] = eligible
        report["acceptance"]["price_mean_ok"] = (
            summary["price"].get("mean", 1.0) <= TARGET_MEAN
        )
        report["acceptance"]["price_max_ok"] = (
            summary["price"].get("max", 1.0) <= TARGET_MAX
        )
        report["acceptance"]["material_mean_ok"] = (
            summary["material"].get("mean", 1.0) <= TARGET_MEAN
        )
        report["acceptance"]["material_max_ok"] = (
            summary["material"].get("max", 1.0) <= TARGET_MAX
        )
    else:
        report["manager"] = {
            "status": "не измерено",
            "reason": f"нет {MANAGER_OUT} (локальный файл с ПДн)",
        }
        report["acceptance"]["price_mean_ok"] = False
        report["acceptance"]["price_max_ok"] = False
    return report


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Стенд приёмки — 2026-12-12",
        "",
        "Все числа получены прогоном скрипта `scripts/benchmark_readiness.py`.",
        "Где измерения нет — это написано явно, оценок «на глаз» нет.",
        "",
        "## Разбор фикстур ПРО100",
        "",
        f"Пройдено: **{report['fixtures']['passed']} из {report['fixtures']['total']}**.",
        "",
        "| Кейс | Деталей (ожид./факт) | Панелей (ожид./факт) | Итог |",
        "|---|---|---|---|",
    ]
    for row in report["fixtures"]["cases"]:
        lines.append(
            f"| {row['case']} | {row.get('expected_details')} / "
            f"{row.get('parsed_details')} | {row.get('expected_panels')} / "
            f"{row.get('parsed_panels')} | {'ok' if row.get('ok') else 'FAIL'} |"
        )
    latency = report["engine_latency"]
    lines += [
        "",
        "## Латентность расчётного движка",
        "",
        (
            f"- медиана: **{latency['median']} с**, p95: **{latency['p95']} с**, "
            f"максимум: **{latency['max']} с** на {latency['iterations']} прогонах;"
        ),
        (
            f"- цель ≤{latency['target_seconds']:.0f} с: "
            f"{'выполнена' if latency['within_target'] else 'НЕ выполнена'}."
        ),
        "- Это только движок: распознавание VLM и сеть не включены.",
        "",
        "## Сверка с расчётом менеджера",
        "",
    ]
    manager = report.get("manager") or {}
    if manager.get("status") == "не измерено":
        lines.append(f"Не измерено: {manager['reason']}.")
    else:
        lines += [
            f"Источник: {manager['source']}. Кейсов: **{manager['cases']}**.",
            "",
            "| Метрика | Кейсов | Медиана | Среднее | Максимум | Воздержались |",
            "|---|---|---|---|---|---|",
        ]
        for metric, stat in manager["by_metric"].items():
            lines.append(
                f"| {metric} | {stat.get('count', 0)} | {stat.get('median', '—')} | "
                f"{stat.get('mean', '—')} | {stat.get('max', '—')} | "
                f"{stat.get('abstained', 0)} |"
            )
        lines += [
            "",
            f"- материалы: {manager['material']}",
            f"- фурнитура: {manager['hardware']}",
            f"- цена: {manager['price']}",
            "",
            manager["note"],
        ]
    recognition = report["recognition"]
    lines += [
        "",
        "## Распознавание",
        "",
        f"Статус: **{recognition['status']}**. {recognition['reason']}.",
        "",
        "## Что это значит для приёмки",
        "",
        (
            f"- Допуск цены: среднее ≤{report['acceptance']['target_mean']:.0%}, "
            f"максимум ≤{report['acceptance']['target_max']:.0%}."
        ),
        f"- Кейсов, пригодных для оценки цены: {report['acceptance']['eligible_cases']}.",
        (
            f"- Материалы (листы ЛДСП + кромка): средняя ошибка "
            f"{manager.get('material', {}).get('mean', '—')}, максимум "
            f"{manager.get('material', {}).get('max', '—')} — "
            f"{'в допуске' if report['acceptance'].get('material_mean_ok') else 'НЕ в допуске'}."
        ),
        (
            "- Кромка/фурнитура из выгрузки ПРО100 неполные — их ошибки нельзя "
            "считать приёмочными без технолога."
        ),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Стенд приёмки")
    parser.add_argument("--manager-out", default=str(MANAGER_OUT))
    parser.add_argument("--fixtures", default=str(FIXTURES))
    parser.add_argument("--expected", default=str(EXPECTED))
    parser.add_argument("--out", default=str(REPORT_MD))
    parser.add_argument("--json", default=str(REPORT_JSON))
    parser.add_argument("--iterations", type=int, default=20)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    manager = None
    manager_path = Path(args.manager_out)
    if manager_path.is_file():
        manager = manager_cases(manager_path)
    else:
        logger.warning("Нет %s — раздел менеджера будет «не измерено»", manager_path)

    fixtures = fixture_parse_cases(Path(args.fixtures), Path(args.expected))
    latency = engine_latency(args.iterations)
    report = build_report(manager, fixtures, latency)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Отчёт: %s", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
