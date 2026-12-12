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
    return {
        "ok": not blockers,
        "checks": checks,
        "blockers": blockers,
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
    return {
        "parser": parser,
        "pricing": pricing,
        "recognition": recognition,
        "reconstruction": {
            "accepted": reconstruction.get("accepted"),
            "error": reconstruction.get("error"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Исполняемая приёмка")
    parser.add_argument("--out", default="temp/acceptance_check.json")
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
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
