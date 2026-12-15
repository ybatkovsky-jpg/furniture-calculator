"""Оценить распознавание на 10 страницах против исходных labels."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import image_analyzer
from app.services.recognition_cache import prompt_version

LABELS_PATH = (
    ROOT / "docs" / "bazis" / "recognition"
    / "RECOGNITION_AUDIT_10_2026-12-15.json"
)
DEFAULT_RUN = (
    ROOT / "docs" / "bazis" / "recognition"
    / "RECOGNITION_RUN_10_2026-12-15.json"
)
OUT_JSON = (
    ROOT / "docs" / "bazis" / "recognition"
    / "RECOGNITION_AUDIT_10_RESULTS_2026-12-15.json"
)
OUT_MD = (
    ROOT / "docs" / "bazis" / "recognition"
    / "RECOGNITION_AUDIT_10_RESULTS_2026-12-15.md"
)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _cached_rows() -> dict[str, dict]:
    cache_dir = ROOT / "data" / "recognition_cache"
    by_key: dict[str, list[Path]] = {}
    for path in cache_dir.glob("*_43f7bae1.json"):
        by_key.setdefault(path.name.split("_")[0], []).append(path)
    labels = _load(LABELS_PATH)
    rows = {}
    for item in labels["items"]:
        image = ROOT / "input_images" / item["image"]
        key = __import__("hashlib").sha256(image.read_bytes()).hexdigest()[:16]
        candidates = by_key.get(key) or []
        if not candidates:
            continue
        payload = _load(candidates[0])["data"]
        rows[item["id"].removeprefix("album-page-")] = {
            "page": item["id"].removeprefix("album-page-"),
            "image": item["image"],
            "zone": payload.get("zone_type"),
            "confidence": payload.get("confidence"),
            "materials": payload.get("materials") or [],
            "total_width_mm": payload.get("total_width_mm"),
            "door_count": payload.get("door_count"),
            "drawer_count": sum(
                int((module.get("drawers") or {}).get("count") or 0)
                if isinstance(module.get("drawers"), dict) else 0
                for module in payload.get("modules") or []
            ),
            "modules": payload.get("modules") or [],
            "source": f"cache:{candidates[0].name}",
        }
    return rows


def _run_rows(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return _cached_rows()
    report = _load(path)
    return {
        str(row.get("page")): row for row in report.get("rows") or []
    }


def _run_meta(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"prompt_version": "43f7bae1", "source": "cache"}
    report = _load(path)
    version = report.get("prompt_version")
    if not version:
        # Определяем сохранённую версию промпта по файлам кэша,
        # созданным этим прогоном.
        rows = report.get("rows") or []
        if rows:
            image = ROOT / "input_images" / rows[0]["image"]
            key = __import__("hashlib").sha256(
                image.read_bytes()
            ).hexdigest()[:16]
            candidates = sorted(
                (ROOT / "data" / "recognition_cache").glob(f"{key}_*.json"),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
            if candidates:
                parts = candidates[0].stem.split("_")
                if len(parts) >= 2:
                    version = parts[1]
    try:
        source = str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        source = str(path)
    return {"prompt_version": version, "source": source}


def _predicted(row: dict) -> dict[str, Any]:
    modules = row.get("modules") or []
    door_count = row.get("door_count")
    if door_count is None:
        door_count = sum(
            int((module.get("facades") or {}).get("count") or 0)
            if isinstance(module.get("facades"), dict) else 0
            for module in modules
        )
    drawer_count = row.get("drawer_count")
    if drawer_count is None:
        drawer_count = sum(
            int((module.get("drawers") or {}).get("count") or 0)
            if isinstance(module.get("drawers"), dict) else 0
            for module in modules
        )
    return {
        "zone": row.get("zone"),
        "total_width_mm": row.get("total_width_mm"),
        "doors": int(door_count or 0),
        "drawers": int(drawer_count or 0),
        "modules": len(modules),
        "shelves": sum(int(module.get("shelves") or 0) for module in modules),
        "niches": sum(
            int(module.get("niches") or 0) for module in modules
        ),
        "materials": len(row.get("materials") or []),
    }


def _zone_match(predicted: str | None, truth: str | None) -> bool | None:
    if not truth or not predicted:
        return None
    p = str(predicted).casefold().replace("угловая ", "").strip()
    t = str(truth).casefold().replace("угловая ", "").strip()
    return p == t or p in t or t in p


def _field_stats(values: list[dict]) -> dict[str, Any]:
    if not values:
        return {"measured": 0}
    abs_errors = [item["abs_error"] for item in values]
    exact = sum(1 for item in values if item["exact"])
    return {
        "measured": len(values),
        "exact": exact,
        "exact_rate": round(exact / len(values), 4),
        "mean_abs_error": round(sum(abs_errors) / len(values), 4),
        "max_abs_error": round(max(abs_errors), 4),
    }


def _apply_fallback(rows: dict[str, dict]) -> dict[str, dict]:
    from app.services import recognition_cache

    result = dict(rows)
    for page, row in list(rows.items()):
        if row.get("modules"):
            continue
        image = ROOT / "input_images" / str(row.get("image") or "")
        if not image.is_file():
            continue
        found = recognition_cache.load_previous_nonempty(
            image, image_analyzer.UNIFIED_PROMPT_V2
        )
        if found is None:
            continue
        payload, filename = found
        data = payload.get("data") or {}
        if not data.get("modules"):
            continue
        replacement = dict(row)
        replacement["modules"] = data.get("modules") or []
        replacement["zone"] = data.get("zone_type") or row.get("zone")
        replacement["materials"] = (
            data.get("materials") or row.get("materials") or []
        )
        replacement["total_width_mm"] = (
            data.get("total_width_mm") or row.get("total_width_mm")
        )
        replacement["door_count"] = data.get("door_count")
        replacement["drawer_count"] = None
        replacement["fallback_file"] = filename
        result[page] = replacement
    return result


def evaluate(run_path: Path, *, apply_fallback: bool = False) -> dict[str, Any]:
    labels = _load(LABELS_PATH)
    run = _run_rows(run_path)
    if apply_fallback:
        run = _apply_fallback(run)
    run_meta = _run_meta(run_path)
    comparisons = {"width": [], "doors": [], "drawers": [], "modules": [],
                   "shelves": [], "niches": [], "materials": []}
    zone_checks = []
    rows = []
    for item in labels["items"]:
        page = item["id"].removeprefix("album-page-")
        truth = item.get("labels") or {}
        row = run.get(page)
        if row is None:
            rows.append({
                "page": page, "id": item["id"],
                "label_status": item["label_status"],
                "missing_prediction": True,
            })
            continue
        predicted = _predicted(row)
        comparison = {
            "page": page,
            "id": item["id"],
            "label_status": item["label_status"],
            "source": item.get("source"),
            "truth": truth,
            "predicted": predicted,
            "errors": {},
        }
        if truth.get("total_width_mm") and predicted["total_width_mm"]:
            error = abs(
                predicted["total_width_mm"] - truth["total_width_mm"]
            ) / truth["total_width_mm"]
            comparison["width_error"] = round(error, 4)
            comparison["errors"]["width"] = round(error, 4)
            comparisons["width"].append({
                "abs_error": error,
                "exact": error <= 0.02,
            })
        for field, key in (
            ("doors", "doors"), ("drawers", "drawers"),
            ("modules", "modules"), ("shelves", "shelves"),
            ("niches", "niches"), ("materials", "materials"),
        ):
            expected = truth.get(field)
            if expected is None:
                continue
            abs_error = abs(predicted[key] - int(expected))
            comparison["errors"][field] = abs_error
            comparisons[field].append({
                "abs_error": abs_error,
                "exact": abs_error == 0,
            })
        zone = _zone_match(predicted.get("zone"), truth.get("zone"))
        if zone is not None:
            comparison["zone_match"] = zone
            zone_checks.append(zone)
        rows.append(comparison)
    fields = {key: _field_stats(values) for key, values in comparisons.items()}
    fields["width"]["mean_relative_error"] = (
        round(
            sum(item["abs_error"] for item in comparisons["width"])
            / len(comparisons["width"]), 4
        )
        if comparisons["width"] else None
    )
    schema_fields = {
        field.name for field in dataclasses.fields(
            image_analyzer.RecognizedModule
        )
    }
    current_prompt = getattr(image_analyzer, "UNIFIED_PROMPT_V2", "")
    run_modules = [
        module
        for row in run.values()
        for module in (row.get("modules") or [])
        if isinstance(module, dict)
    ]
    prompt_lower = current_prompt.casefold()
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "labels": str(LABELS_PATH.relative_to(ROOT)),
        "recognition_source": (
            str(run_path.relative_to(ROOT))
            if run_path.is_file() else "data/recognition_cache/*_43f7bae1.json"
        ),
        "prompt_version_run": run_meta.get("prompt_version"),
        "prompt_version_current": prompt_version(current_prompt)
        if current_prompt else None,
        "fallback_applied": apply_fallback,
        "pages": len(labels["items"]),
        "metrics": fields,
        "zone": {
            "measured": len(zone_checks),
            "exact": sum(1 for value in zone_checks if value),
            "exact_rate": round(
                sum(1 for value in zone_checks if value)
                / len(zone_checks), 4
            ) if zone_checks else None,
        },
        "schema_audit": {
            "run_modules_have_niches": any(
                "niches" in module for module in run_modules
            ),
            "run_modules_have_uncertain_fields": any(
                "uncertain_fields" in module for module in run_modules
            ),
            "recognized_module_has_niches": "niches" in schema_fields,
            "recognized_module_has_uncertain_fields": (
                "uncertain_fields" in schema_fields
            ),
            "recognized_module_has_shelves": "shelves" in schema_fields,
            "prompt_mentions_shelves": "полк" in prompt_lower,
            "prompt_mentions_niches": "ниш" in prompt_lower,
            "materials_scope": "page-global list, not per module",
            "shelves_default_in_parser": "module_data.get('shelves', 0)",
        },
        "rows": rows,
        "note": (
            "Пять страниц подтверждены брифом собственника; пять — "
            "agent_reviewed по исходным чертежам, ожидают технолога. "
            "Пустые поля эталона в метрики не входят."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Аудит распознавания на 10 страницах альбома",
        "",
        f"Источник результата: `{report['recognition_source']}`. "
        f"Prompt прогона: `{report.get('prompt_version_run')}`. "
        f"Текущий prompt после правки: `{report['prompt_version_current']}`.",
        "",
        "| Поле | Измерено | Точно | Точность | Средняя ошибка | Максимум |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for field in ("width", "doors", "drawers", "modules",
                  "shelves", "niches", "materials"):
        stats = report["metrics"].get(field) or {}
        mean = stats.get("mean_relative_error", stats.get("mean_abs_error"))
        lines.append(
            f"| {field} | {stats.get('measured', 0)} | "
            f"{stats.get('exact', 0)} | {stats.get('exact_rate', 0)} | "
            f"{mean if mean is not None else '—'} | "
            f"{stats.get('max_abs_error', '—')} |"
        )
    lines += [
        "",
        f"Зона: {report['zone']}.",
        "",
        (f"Fallback предыдущего кэша применён: {report.get('fallback_applied')}. "
         if report.get("fallback_applied") else "")
        + "Ограничения исходных данных: поля, которые эталон не содержит, "
        "не оцениваются. Для 5 страниц с брифом собственника нет эталонов "
        "модулей/ящиков/полок/ниш/материалов. Baseline-прогон выполнялся "
        "до добавления niches/uncertain_fields; текущая схема их уже "
        "содержит, требуется повторный прогон. Полки в парсере по "
        "умолчанию 0.",
        "",
        "| Страница | Статус эталона | Ширина | Двери | Ящики | Модули | "
        "Полки | Ниши | Материалы | Ошибки |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in report["rows"]:
        if row.get("missing_prediction"):
            lines.append(
                f"| {row['page']} | {row['label_status']} | нет ответа | | | | | | | |"
            )
            continue
        pred = row["predicted"]
        errors = row.get("errors") or {}
        lines.append(
            f"| {row['page']} | {row['label_status']} | "
            f"{pred['total_width_mm']} | {pred['doors']} | "
            f"{pred['drawers']} | {pred['modules']} | "
            f"{pred['shelves']} | {pred['niches']} | "
            f"{pred['materials']} | "
            f"{', '.join(f'{k}:{v}' for k, v in errors.items()) or '—'} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default=str(DEFAULT_RUN))
    parser.add_argument("--apply-fallback", action="store_true")
    parser.add_argument("--out-json", default="")
    parser.add_argument("--out-md", default="")
    args = parser.parse_args()
    report = evaluate(
        Path(args.run).resolve(), apply_fallback=args.apply_fallback
    )
    out_json = Path(args.out_json) if args.out_json else OUT_JSON
    out_md = Path(args.out_md) if args.out_md else OUT_MD
    if args.apply_fallback:
        out_json = out_json.with_name(
            out_json.name.replace("_RESULTS_", "_RESULTS_FALLBACK_")
        )
        out_md = out_md.with_name(
            out_md.name.replace("_RESULTS_", "_RESULTS_FALLBACK_")
        )
    out_json.write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    out_md.write_text(render(report), encoding="utf-8")
    print(json.dumps({
        "recognition_source": report["recognition_source"],
        "prompt_version_current": report["prompt_version_current"],
        "metrics": report["metrics"],
        "zone": report["zone"],
        "schema_audit": report["schema_audit"],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
