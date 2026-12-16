"""Этап 7A: аудит сохранённых ответов и программных ограничений без API."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import image_analyzer  # noqa: E402
from app.services.recognition_replay import reprocess_observation  # noqa: E402

OUTPUT = ROOT / "docs" / "sales_rules" / "STAGE7A_AUDIT_2026-12-16.json"


def _prompt_audit() -> dict[str, Any]:
    prompt_file = ROOT / "prompts" / "unified.txt"
    file_text = prompt_file.read_text(encoding="utf-8").replace("\r\n", "\n")
    embedded = image_analyzer._UNIFIED_PROMPT_V2_EMBEDDED.replace("\r\n", "\n")
    import hashlib

    return {
        "prompt_version": image_analyzer.PROMPT_VERSION,
        "file_chars": len(file_text),
        "embedded_chars": len(embedded),
        "sync": file_text == embedded,
        "file_sha256": hashlib.sha256(file_text.encode("utf-8")).hexdigest(),
        "embedded_sha256": hashlib.sha256(embedded.encode("utf-8")).hexdigest(),
    }


def _reprocess(raw: dict[str, Any], *, source: str) -> dict[str, Any]:
    try:
        result = reprocess_observation(raw)
    except Exception as exc:  # noqa: BLE001
        return {"source": source, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    accounting = result.get("observation_accounting") or {}
    return {
        "source": source,
        "ok": True,
        "raw_facades": accounting.get("raw_facades"),
        "parsed_observations": accounting.get("parsed_observations"),
        "carcasses": accounting.get("carcasses"),
        "children": accounting.get("grouped_observations"),
        "lost_after_grouping": accounting.get("lost_after_grouping"),
        "unaccounted": accounting.get("unaccounted"),
        "objects": len(result.get("objects") or []),
        "zones": sorted({
            obj.get("zone") for obj in result.get("objects") or []
        }),
    }


def main() -> int:
    results: list[dict[str, Any]] = []
    cache_missing_fields: list[dict[str, Any]] = []
    # 1. Сохранённые трассы.
    for path in sorted((ROOT / "data" / "recognition_diagnostics").glob(
        "*/files/parsed_response.json"
    )):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get("facades"), list):
            results.append(_reprocess(raw, source=str(path.relative_to(ROOT))))
    # 2. Кэш распознавания.
    for path in sorted((ROOT / "data" / "recognition_cache").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw = data.get("raw_observation")
        if not isinstance(raw, dict) or not isinstance(raw.get("facades"), list):
            continue
        results.append(_reprocess(raw, source=str(path.relative_to(ROOT))))
        if "has_glass_facades" not in raw or "drawer_counts" not in raw:
            cache_missing_fields.append({
                "file": path.name,
                "has_glass_facades": "has_glass_facades" in raw,
                "drawer_counts": "drawer_counts" in raw,
            })
    # 3. Сохранённые независимые примеры.
    saved = ROOT / "tests" / "fixtures" / "recognition" / "saved_examples.json"
    if saved.is_file():
        data = json.loads(saved.read_text(encoding="utf-8"))
        for item in data.get("examples") or []:
            raw = item.get("raw_observation")
            if isinstance(raw, dict):
                results.append(_reprocess(raw, source=item.get("id") or "saved"))

    failed = [item for item in results if not item.get("ok")]
    lost = [
        item for item in results
        if item.get("lost_after_grouping") or item.get("unaccounted")
    ]
    report = {
        "date": "2026-12-16",
        "prompt": _prompt_audit(),
        "saved_responses": {
            "processed": len(results),
            "failed": len(failed),
            "with_loss_after_grouping": len(lost),
            "items": results,
        },
        "legacy_cache_missing_index_fields": cache_missing_fields,
        "findings_fixed_in_7a": [
            "cache save lost has_glass_facades and drawer_counts",
            "drawer_counts silently clamped to 4",
            "scale_calc forcibly replaced widths <200 to 250 and >1200 to 1000",
            "two-level parser treated stray drawer_count on niches/panels as drawers",
            "two-level crop padding could clip the top of a carcass",
            "sales handoff lost fronts/glass/niches/appliances/opening and forced 180 mm",
        ],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("7A audit:", OUTPUT)
    print("processed", len(results), "failed", len(failed), "lost", len(lost))
    print("prompt sync", report["prompt"]["sync"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
