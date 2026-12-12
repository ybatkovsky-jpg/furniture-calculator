"""Сравнение методов распознавания A/D/E (и C, если прогон есть).

A — один глобальный запрос (текущий `analyze_page`).
D — два независимых прохода + согласие по дверям и пространственная
    дедупликация точных дублей модулей.
E — параметрическая проверка A: корпус не шире 1200 мм, широкий ряд делится;
    геометрическая согласованность (покрытие, двери на метр).
C — отдельные области изображения в исходном разрешении (отдельный скрипт
    `region_recognition.py`, результат читается, если он есть).
B — глобальный анализ + повторный анализ каждого модуля — **не измерен**:
    в сохранённых ответах нет bbox модулей, а без него кроп не к чему
    привязать. Это записано как ограничение, а не выдуманный результат.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\recognition_methods.py
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
from pathlib import Path
from typing import Any

logger = logging.getLogger("recognition_methods")

PAGES = ("0001", "0002", "0008", "0011")
MAX_CARCASS = 1200
GOLDEN = Path("tests") / "fixtures" / "album_golden.json"
DEFAULT_OUT = Path("docs") / "recognition_methods_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "recognition_methods.json"


def _load(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _result(page: str) -> dict[str, Any] | None:
    return _load(Path("temp") / f"vlm_{page}" / "result.json")


def _meta(data: dict[str, Any]) -> dict[str, Any]:
    return (data.get("recognition") or {}).get("meta") or {}


def _modules(data: dict[str, Any]) -> list[dict[str, Any]]:
    return (data.get("recognition") or {}).get("modules_payload") or []


def _doors(modules: list[dict[str, Any]]) -> int:
    return sum(int((module.get("facades") or {}).get("count") or 0) for module in modules)


def _split_capped(modules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Разделить широкие корпуса на части ≤1200, сохранив число фасадов."""
    result = []
    for module in modules:
        width = int(module.get("width") or 0)
        facades = int((module.get("facades") or {}).get("count") or 0)
        if width <= MAX_CARCASS or facades <= 1:
            result.append(module)
            continue
        parts = max(1, (width + MAX_CARCASS - 1) // MAX_CARCASS)
        base = width // parts
        remaining_doors = facades
        for index in range(parts):
            part_width = base if index < parts - 1 else width - base * (parts - 1)
            if index == parts - 1:
                part_doors = remaining_doors
            else:
                part_doors = max(
                    1, round(facades * part_width / max(1, width))
                )
                part_doors = min(part_doors, max(1, remaining_doors - (parts - index - 1)))
            remaining_doors -= part_doors
            result.append(
                {
                    **module,
                    "width": part_width,
                    "facades": {
                        **(module.get("facades") or {}),
                        "count": part_doors,
                    },
                }
            )
    return result


def _dedup_exact(modules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Точные дубли W×D×H×type — один модуль с quantity, двери сохраняются."""
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for module in modules:
        key = (
            module.get("type"),
            module.get("width"),
            module.get("depth"),
            module.get("height"),
        )
        groups.setdefault(key, []).append(module)
    result = []
    for mods in groups.values():
        first = dict(mods[0])
        if len(mods) > 1:
            first["quantity"] = len(mods)
        result.append(first)
    return result


def _consensus(page: str) -> dict[str, Any] | None:
    payload = _load(Path("temp") / "vlm_repeatability.json") or []
    return next((row for row in payload if row.get("page") == page), None)


def build() -> dict[str, Any]:
    golden = {item["page"]: item for item in _load(GOLDEN)["pages"]}
    rows: list[dict[str, Any]] = []
    for page in PAGES:
        data = _result(page)
        if not data:
            continue
        truth = golden.get(page) or {}
        modules = _modules(data)
        base_doors = int(_meta(data).get("door_count") or _doors(modules))
        rows.append(
            {
                "page": page,
                "method": "A",
                "doors": base_doors,
                "truth_doors": truth.get("doors"),
                "modules": len(modules),
                "max_width": max((int(m.get("width") or 0) for m in modules), default=0),
                "seconds": data.get("total_seconds"),
                "calls": 1,
            }
        )
        # D — два прохода (если есть) + дедуп точных дублей.
        second_path = (
            Path("temp") / f"vlm_{page}_run2" / "result.json"
            if page == "0001"
            else Path("temp") / f"vlm_{page}_probe" / "result.json"
        )
        second = _load(second_path)
        consensus = _consensus(page)
        if second and consensus:
            deduped = _dedup_exact(modules)
            rows.append(
                {
                    "page": page,
                    "method": "D",
                    "doors": consensus.get("consensus_doors"),
                    "truth_doors": truth.get("doors"),
                    "modules": max(len(deduped), len(_modules(second))),
                    "max_width": max(
                        (int(m.get("width") or 0) for m in deduped), default=0
                    ),
                    "seconds": round(
                        float(data.get("total_seconds") or 0)
                        + float(second.get("total_seconds") or second.get("seconds") or 0),
                        1,
                    ),
                    "calls": 2,
                    "reliable": consensus.get("reliable"),
                }
            )
        # E — параметрическая проверка A.
        capped = _split_capped(modules)
        rows.append(
            {
                "page": page,
                "method": "E",
                "doors": _doors(capped),
                "truth_doors": truth.get("doors"),
                "modules": len(capped),
                "max_width": max((int(m.get("width") or 0) for m in capped), default=0),
                "seconds": data.get("total_seconds"),
                "calls": 1,
            }
        )
    # C — только если прогон есть (0001).
    region = _load(Path("temp") / "region_0001" / "result.json")
    truth = golden.get("0001") or {}
    if region:
        rows.append(
            {
                "page": "0001",
                "method": "C",
                "doors": region.get("doors_sum"),
                "truth_doors": truth.get("doors"),
                "modules": region.get("modules_sum"),
                "max_width": None,
                "seconds": region.get("seconds"),
                "calls": region.get("calls"),
            }
        )
    return {"rows": rows, "note_b": "метод B не измерен: нет bbox модулей"}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for method in ("A", "C", "D", "E"):
        subset = [row for row in rows if row["method"] == method]
        if not subset:
            continue
        deltas = [
            abs(int(row["doors"]) - int(row["truth_doors"]))
            for row in subset
            if row.get("doors") is not None and row.get("truth_doors") is not None
        ]
        times = [row["seconds"] for row in subset if row.get("seconds") is not None]
        result[method] = {
            "pages": len(subset),
            "doors_exact": sum(1 for delta in deltas if delta == 0),
            "mean_door_error": round(statistics.fmean(deltas), 3) if deltas else None,
            "median_seconds": round(statistics.median(times), 1) if times else None,
            "calls": sum(int(row["calls"] or 0) for row in subset),
        }
    return result


def render(payload: dict[str, Any]) -> str:
    rows = payload["rows"]
    summary = payload["summary"]
    lines = [
        "# Сравнение методов распознавания — 2026-12-12",
        "",
        ("Одни и те же листы, разные методы. Ошибка — по дверям относительно "
        "эталона альбома; модули/фасады без независимой разметки не оцениваются."),
        "",
        "| Лист | Метод | Двери | Истина | Модулей | Max ширина | Время, с | Вызовов |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['page']} | {row['method']} | {row['doors']} | "
            f"{row['truth_doors']} | {row['modules']} | "
            f"{row['max_width'] if row['max_width'] is not None else '—'} | "
            f"{row['seconds']} | {row['calls']} |"
        )
    lines += [
        "",
        "Сводка:",
        "",
        "| Метод | Листов | Двери точно | Средняя ошибка | Медиана времени | Вызовов |",
        "|---|---|---|---|---|---|",
    ]
    for method, stat in summary.items():
        lines.append(
            f"| {method} | {stat['pages']} | {stat['doors_exact']} | "
            f"{stat['mean_door_error']} | {stat['median_seconds']} | {stat['calls']} |"
        )
    lines += [
        "",
        "Ограничения:",
        "",
        ("- **B** (глобальный + повторный анализ модулей) не измерен: в "
        "сохранённых ответах нет bbox модулей, кроп не к чему привязать."),
        ("- **C** измерен только на 0001 (4 области): фрагменты режут двери, "
        "поэтому результат хуже целого листа."),
        ("- Стоимость API в рублях не измерялась: провайдер не отдаёт цену в "
        "ответе; число вызовов — прокси-показатель."),
        "",
        ("Вывод: A — лучший по времени и числу вызовов; D не даёт устойчивого "
        "выигрыша (0001 исправляет, 0002 нет); E убирает ложные корпуса >1200, "
        "но не меняет число дверей. Для точности дверей нужна разметка "
        "модулей/ниш, а не новый множитель."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сравнение методов распознавания")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    payload = build()
    payload["summary"] = summarize(payload["rows"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(payload), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Отчёт: %s; сводка: %s", out, json.dumps(payload["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
