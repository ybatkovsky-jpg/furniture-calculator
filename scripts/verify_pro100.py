"""Контрольная проверка разбора всех выгрузок ПРО100.

Фиксированные TAB-колонки и эталонные числа независимого парсера:

* 51 выгрузка — 6 748 деталей, 1 932,965444 м²;
* 47 уникальных — 6 402 детали, 1 776,062613 м².

Любое расхождение — ошибка разбора, а не «допуск». Скрипт возвращает 1,
если контроль не сошёлся.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\verify_pro100.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from pro100_dataset import scan, summarize  # noqa: E402

EXPECTED = {
    "projects": 51,
    "unique_projects": 47,
    "pieces": 6748,
    "area_m2": 1932.965444,
    "unique_pieces": 6402,
    "unique_area_m2": 1776.062613,
}
TOLERANCE = 1e-6


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Контроль разбора ПРО100")
    parser.add_argument("--root", default="docs/pro100_reports")
    parser.add_argument("--out", default="temp/pro100_verify.json")
    args = parser.parse_args(argv)

    projects = scan(Path(args.root))
    actual = summarize(projects)
    checks = {}
    ok = True
    for key, expected in EXPECTED.items():
        value = actual.get(key)
        if isinstance(expected, float):
            passed = value is not None and abs(float(value) - expected) <= TOLERANCE
        else:
            passed = value == expected
        checks[key] = {"expected": expected, "actual": value, "ok": passed}
        ok = ok and passed

    payload = {"ok": ok, "checks": checks, "actual": actual}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
