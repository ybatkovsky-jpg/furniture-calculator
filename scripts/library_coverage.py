"""P1/P5: покрытие библиотеки на сохранённых результатах распознавания."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.module_matcher import ranked_modules  # noqa: E402

SOURCES = [
    ("0001", "temp/vlm_0001_p2/result.json"),
    ("0011", "temp/vlm_0011_p2c/result.json"),
    ("0002", "temp/vlm_0002_p2f/result.json"),
    ("design_01", "temp/vlm_yusiti_p2b/result.json"),
]


def main() -> int:
    rows = []
    total = matched = confirmed = 0
    scores = []
    for page, path in SOURCES:
        if not Path(path).exists():
            continue
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        modules = data["recognition"]["modules_payload"]
        page_total = page_matched = page_confirmed = 0
        for module in modules:
            page_total += 1
            candidate = SimpleNamespace(
                type=module.get("type"),
                width=module.get("width", 0),
                depth=module.get("depth", 0),
                height=module.get("height", 0),
                facades=module.get("facades") or {},
                drawers=module.get("drawers") or {},
            )
            ranked = ranked_modules(candidate, limit=1)
            if ranked:
                page_matched += 1
                scores.append(ranked[0]["score"])
                if ranked[0].get("confirmed"):
                    page_confirmed += 1
        total += page_total
        matched += page_matched
        confirmed += page_confirmed
        rows.append(
            {
                "page": page,
                "modules": page_total,
                "matched": page_matched,
                "confirmed": page_confirmed,
                "coverage": round(page_matched / page_total, 3) if page_total else 0,
            }
        )
    payload = {
        "rows": rows,
        "modules": total,
        "matched": matched,
        "confirmed": confirmed,
        "coverage": round(matched / total, 3) if total else 0,
        "mean_score": round(sum(scores) / len(scores), 3) if scores else None,
    }
    Path("temp/library_coverage.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Покрытие библиотеки конструкций — 2026-12-13",
        "",
        f"Модулей: **{total}**; найдено в библиотеке: **{matched}** "
        f"({payload['coverage']:.0%}); подтверждённых: **{confirmed}**; "
        f"средний score: **{payload['mean_score']}**.",
        "",
        "| Лист | Модулей | Найдено | Подтверждено | Покрытие |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['page']} | {row['modules']} | {row['matched']} | "
            f"{row['confirmed']} | {row['coverage']:.0%} |"
        )
    Path("docs/library_coverage_2026-12-13.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
