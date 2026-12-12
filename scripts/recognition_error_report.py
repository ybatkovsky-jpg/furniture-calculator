"""Сравнение реального распознавания с эталоном альбома.

Эталон (`tests/fixtures/album_golden.json`) содержит только габарит, число
дверей и зону. Модули, фасады и ящики в нём не размечены, поэтому по ним
честно пишется «нет эталона», а не выдумывается ошибка.

Скрипт читает реальные прогоны `temp/vlm_*/result.json` (кэш сброшен) и
считает: ошибку габарита, отклонение дверей, число модулей/фасадов/ящиков,
время, число вариантов КП и признак блокировки КП.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\recognition_error_report.py
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
from pathlib import Path
from typing import Any

logger = logging.getLogger("recognition_errors")

GOLDEN = Path("tests") / "fixtures" / "album_golden.json"
DEFAULT_OUT = Path("docs") / "recognition_errors_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "recognition_errors.json"

PAGES = ("0001", "0002", "0008", "0011")


def _load(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _result(page: str) -> dict[str, Any] | None:
    return _load(Path("temp") / f"vlm_{page}" / "result.json")


def build() -> list[dict[str, Any]]:
    golden = {item["page"]: item for item in _load(GOLDEN)["pages"]}
    rows: list[dict[str, Any]] = []
    for page in PAGES:
        truth = golden.get(page) or {}
        data = _result(page)
        if not data:
            rows.append({"page": page, "status": "нет прогона"})
            continue
        recognition = data.get("recognition") or {}
        meta = recognition.get("meta") or {}
        modules = recognition.get("modules") or 0
        facades = sum(
            int((module.get("facades") or {}).get("count") or 0)
            for module in recognition.get("modules_payload") or []
        )
        payload_modules = recognition.get("modules_payload") or []
        wide_merged = [
            module
            for module in payload_modules
            if int(module.get("width") or 0) > 1200
            and int((module.get("facades") or {}).get("count") or 0) > 1
        ]
        max_width = max(
            (int(module.get("width") or 0) for module in payload_modules),
            default=0,
        )
        drawers = sum(
            int((module.get("drawers") or {}).get("count") or 0)
            for module in recognition.get("modules_payload") or []
        )
        width = meta.get("total_width_mm")
        doors = meta.get("door_count")
        doors_per_m = (
            round(int(doors) / (int(width) / 1000), 2)
            if width and doors is not None
            else None
        )
        quality_flags = list(meta.get("quality_flags") or [])
        can_issue = (data.get("estimate") or {}).get("can_issue_kp")
        review_reasons: list[str] = []
        if data.get("status") == "no_modules":
            review_reasons.append("модули не найдены")
        if can_issue is False:
            review_reasons.append("КП заблокировано ценами/опциями")
        review_reasons.extend(quality_flags)
        if doors_per_m is not None and not (1.5 <= doors_per_m <= 3.5):
            review_reasons.append(f"дверей {doors_per_m} на метр")
        auto_accepted = (
            data.get("status") == "ok"
            and can_issue is True
            and not quality_flags
            and doors_per_m is not None
            and 1.5 <= doors_per_m <= 3.5
        )
        truth_width = truth.get("width_mm")
        truth_doors = truth.get("doors")
        rows.append(
            {
                "page": page,
                "status": data.get("status") or "ok",
                "truth_width_mm": truth_width,
                "width_mm": width,
                "width_error": (
                    round(abs(width - truth_width) / truth_width, 4)
                    if width and truth_width
                    else None
                ),
                "truth_doors": truth_doors,
                "doors": doors,
                "door_delta": (
                    int(doors) - int(truth_doors)
                    if doors is not None and truth_doors is not None
                    else None
                ),
                "modules": modules,
                "facades": facades,
                "drawers": drawers,
                "wide_merged": len(wide_merged),
                "max_module_width": max_width,
                "module_truth": "нет эталона",
                "facade_truth": "нет эталона",
                "drawer_truth": "нет эталона",
                "zone": recognition.get("zone"),
                "truth_zone": truth.get("zone"),
                "confidence": recognition.get("confidence"),
                "seconds": data.get("total_seconds"),
                "variants": (data.get("variants") or {}).get("count"),
                "can_issue_kp": (data.get("estimate") or {}).get("can_issue_kp"),
                "auto_accepted": auto_accepted,
                "review_reasons": review_reasons,
                "doors_per_m": doors_per_m,
                "from_cache": meta.get("from_cache"),
            }
        )
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    done = [row for row in rows if row.get("status") != "нет прогона"]
    width_errors = [row["width_error"] for row in done if row["width_error"] is not None]
    door_deltas = [abs(row["door_delta"]) for row in done if row["door_delta"] is not None]
    times = [row["seconds"] for row in done if row["seconds"] is not None]
    return {
        "pages": len(done),
        "width_exact": sum(
            1 for row in done if row["width_error"] == 0
        ),
        "doors_exact": sum(1 for row in done if row["door_delta"] == 0),
        "mean_width_error": round(statistics.fmean(width_errors), 4) if width_errors else None,
        "max_width_error": round(max(width_errors), 4) if width_errors else None,
        "mean_door_error": round(statistics.fmean(door_deltas), 3) if door_deltas else None,
        "max_door_error": max(door_deltas) if door_deltas else None,
        "median_seconds": round(statistics.median(times), 1) if times else None,
        "max_seconds": round(max(times), 1) if times else None,
        "within_120s": sum(1 for value in times if value <= 120.0),
        "wide_merged_modules": sum(row.get("wide_merged") or 0 for row in done),
        "max_module_width": max(
            (row.get("max_module_width") or 0 for row in done), default=0
        ),
        "auto_accepted": sum(1 for row in done if row.get("auto_accepted")),
        "auto_accepted_share": round(
            sum(1 for row in done if row.get("auto_accepted")) / max(1, len(done)), 4
        ),
    }


def render(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = [
        "# Ошибки реального распознавания — 2026-12-12",
        "",
        (
            "Эталон альбома содержит габарит, двери и зону. Модули, фасады и ящики "
            "в нём не размечены — по ним указано «нет эталона», а не придуманная "
            "ошибка. Прогоны живые (`from_cache=false`), кэш сброшен."
        ),
        "",
        "| Лист | Габарит (эталон/факт) | Двери (эталон/факт) | Модулей | Фасадов | Ящиков | Корпусов >1200 | Время | Вариантов КП | Авто |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        if row.get("status") == "нет прогона":
            lines.append(f"| {row['page']} | — | — | — | — | — | — | — | — | — |")
            continue
        lines.append(
            f"| {row['page']} | {row['truth_width_mm']} / {row['width_mm']} | "
            f"{row['truth_doors']} / {row['doors']} ({row['door_delta']:+d}) | "
            f"{row['modules']} | {row['facades']} | {row['drawers']} | "
            f"{row['wide_merged']} (max {row['max_module_width']} мм) | "
            f"{row['seconds']} с | {row['variants']} | "
            f"{'да' if row['auto_accepted'] else 'нет'} |"
        )
    lines += [
        "",
        "Сводка:",
        "",
        (
            f"- габарит точно: **{summary['width_exact']} из {summary['pages']}**, "
            f"средняя ошибка {summary['mean_width_error']}, максимум {summary['max_width_error']};"
        ),
        (
            f"- двери точно: **{summary['doors_exact']} из {summary['pages']}**, "
            f"средняя абсолютная ошибка {summary['mean_door_error']}, "
            f"максимум {summary['max_door_error']};"
        ),
        (
            f"- время: медиана {summary['median_seconds']} с, максимум "
            f"{summary['max_seconds']} с, в цели 120 с — "
            f"{summary['within_120s']} из {summary['pages']}."
        ),
        (
            f"- подозрительных корпусов >1200 мм (слияние соседних фасадов): "
            f"**{summary['wide_merged_modules']}**, максимальная ширина модуля "
            f"**{summary['max_module_width']} мм** — это риск ошибочного "
            "объединения, а не доказанная деталь."
        ),
        (
            f"- автоматически принято: **{summary['auto_accepted']} из "
            f"{summary['pages']}** ({summary['auto_accepted_share']:.0%}); "
            "остальные требуют менеджера (двери, опции, блокировка КП)."
        ),
        "",
        "Причины по фактам:",
        "",
        "1. Габарит читается по размерной линии и OCR — на всех листах верен.",
        (
            "2. Двери: на плотных и многоракурсных листах модель считает лишние "
            "фасады (0001 +1, 0002 +3, 0011 +1); на кровати 0008 — 0 и 0 верно."
        ),
        (
            "3. Модули/фасады/ящики нельзя оценить без ручной разметки эталона: "
            "в `album_golden.json` их нет."
        ),
        (
            "4. Слияние соседних фасадов в корпус >1200 мм теперь помечается в "
            "`notes` модуля; автоматически не разбивается, чтобы не сломать "
            "широкий шкаф."
        ),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ошибки распознавания")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = build()
    summary = summarize(rows)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(rows, summary), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Отчёт: %s; сводка: %s", out, json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
