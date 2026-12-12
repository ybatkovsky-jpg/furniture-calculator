"""Повторяемость реального VLM: два независимых прохода и согласие.

Пишет обезличенный отчёт: числа дверей/модулей, согласие, решение правила
`two_pass` и совпадение с эталоном альбома. Кэш в прогонах сбрасывался;
`from_cache` показывается явно, чтобы нельзя было выдать кэш за новый вызов.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\vlm_repeatability.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.services.two_pass import PassMetrics, consensus

logger = logging.getLogger("vlm_repeatability")

DEFAULT_OUT = Path("docs") / "vlm_repeatability_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "vlm_repeatability.json"

CASES = (
    {
        "page": "0001",
        "truth_doors": 2,
        "first": Path("temp") / "vlm_0001" / "result.json",
        "second": Path("temp") / "vlm_0001_run2" / "result.json",
    },
    {
        "page": "0002",
        "truth_doors": 15,
        "first": Path("temp") / "vlm_0002" / "result.json",
        "second": Path("temp") / "vlm_0002_probe" / "result.json",
    },
)


def _load(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _meta(data: dict[str, Any]) -> dict[str, Any]:
    """Метаданные: сквозной прогон кладёт их в recognition, probe — наверх."""
    return data.get("recognition", {}).get("meta") or data.get("meta") or {}


def _module_count(data: dict[str, Any]) -> int:
    if "recognition" in data:
        return int(data["recognition"]["modules"])
    return int(data.get("modules") or 0)


def _metrics(data: dict[str, Any]) -> PassMetrics:
    meta = _meta(data)
    return PassMetrics(
        doors=int(meta.get("door_count") or 0),
        modules=_module_count(data),
        confidence=data.get("recognition", {}).get("confidence")
        or data.get("confidence"),
    )


def build() -> list[dict[str, Any]]:
    rows = []
    for case in CASES:
        first = _load(case["first"])
        second = _load(case["second"])
        if not first or not second:
            rows.append({"page": case["page"], "status": "нет результата"})
            continue
        a = _metrics(first)
        b = _metrics(second)
        result = consensus(a, b)
        rows.append(
            {
                "page": case["page"],
                "truth_doors": case["truth_doors"],
                "first": {
                    "doors": a.doors,
                    "modules": a.modules,
                    "from_cache": _meta(first).get("from_cache"),
                    "seconds": first.get("total_seconds"),
                },
                "second": {
                    "doors": b.doors,
                    "modules": b.modules,
                    "from_cache": _meta(second).get("from_cache"),
                    "seconds": second.get("total_seconds") or second.get("seconds"),
                },
                "agreement": result.agreement,
                "consensus_doors": result.doors,
                "consensus_ok": result.doors == case["truth_doors"],
                "reliable": result.reliable,
                "flags": result.flags,
            }
        )
    return rows


def render(rows: list[dict[str, Any]]) -> str:
    lines = [
        "# Повторяемость реального VLM — 2026-12-12",
        "",
        (
            "Два независимых прохода по одному листу; кэш сбрасывался, "
            "`from_cache` указан. Правило согласия — `app/services/two_pass.py`: "
            "при согласии ≥0,90 берётся меньшее число дверей, иначе флаг менеджеру."
        ),
        "",
        "| Лист | Проход 1 | Проход 2 | Согласие | Решение | Истина | Итог | Флаги |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        if row.get("status"):
            lines.append(f"| {row['page']} | — | — | — | — | — | {row['status']} | — |")
            continue
        first = row["first"]
        second = row["second"]
        lines.append(
            f"| {row['page']} | {first['doors']} дверей / {first['modules']} мод. "
            f"({'кэш' if first['from_cache'] else 'live'}) | "
            f"{second['doors']} дверей / {second['modules']} мод. "
            f"({'кэш' if second['from_cache'] else 'live'}) | "
            f"{row['agreement']} | {row['consensus_doors']} | "
            f"{row['truth_doors']} | "
            f"{'совпало' if row['consensus_ok'] else 'НЕ совпало'} | "
            f"{'; '.join(row['flags']) or '—'} |"
        )
    lines += [
        "",
        "Выводы:",
        "",
        (
            "- **0001**: проходы 3 и 2, согласие 0,80 — правило берёт 2 (истина 2), "
            "но ставит флаг «проходы расходятся»: автоматически принимать нельзя "
            "без подтверждения."
        ),
        (
            "- **0002**: проходы 18 и второе живое число; переспрос по виду спереди "
            "даёт 15 дверей, но всего 7 модулей (только фронт), поэтому его нельзя "
            "подставлять как полный состав. Устойчивый пересчёт дверей — блокер."
        ),
        (
            "- Кэш и переспрос должны быть видны в отчёте: иначе «два прохода» "
            "могут оказаться одним вызовом."
        ),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Повторяемость VLM")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = build()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(rows), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Отчёт: %s", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
