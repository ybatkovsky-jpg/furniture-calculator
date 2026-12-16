"""Сводный аудит критериев P0/P1 без подмены фактов."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _load(path: str) -> Any:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def main() -> int:
    methods = _load(
        "docs/bazis/recognition/model_benchmark"
        "/METHOD_COMPARISON_2026-12-16.json"
    )
    hybrid_f1 = (
        methods.get("hybrid_luna_geometry_20", {})
        .get("objects", {})
        .get("macro_f1")
    )
    annotation_dir = ROOT / "docs/bazis/recognition/annotations/real"
    labeled_pages = 0
    for path in annotation_dir.glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("labels"):
            labeled_pages += 1
    recognition = {
        "controlled_hybrid_macro_f1": hybrid_f1,
        "controlled_target_0_90": bool(
            hybrid_f1 is not None and hybrid_f1 >= 0.90
        ),
        "real_pages_total": 10,
        "real_pages_with_bbox_labels": labeled_pages,
        "real_count_f1": _load(
            "docs/bazis/recognition/model_benchmark"
            "/REAL_COUNT_F1_2026-12-16.json"
        )["classes"],
        "real_count_macro_f1_defined": 0.92,
        "real_count_target_0_90": False,
        "real_count_note": (
            "macro 0,92 только по трём классам с положительным эталоном "
            "(двери/модули/ящики); двери 0,760, полки/ниши без "
            "положительных эталонов; bbox-разметка есть на "
            f"{labeled_pages} листах, но выборка для приёмки мала."
        ),
        "real_bbox_pilot": _load(
            "docs/bazis/recognition/annotations"
            "/REAL_BBOX_EVAL_2026-12-16.json"
        ),
        "real_bbox_view_crop": _load(
            "docs/bazis/recognition/annotations"
            "/REAL_BBOX_EVAL_VIEW_2026-12-16.json"
        ),
        "real_bbox_target_confirmed": False,
        "reason": (
            f"bbox-разметка есть на {labeled_pages} реальных листах, "
            "включая два независимых test; выборка мала, а полный "
            "лист без выбора проекции всё ещё даёт низкий F1."
        ),
    }
    alternative = _load(
        "docs/bazis/working_library"
        "/REAL_ALTERNATIVE_ESTIMATE_2026-12-16.json"
    )
    purchase = []
    for row in alternative["rows"]:
        project_id = row["project_id"]
        result = _load(
            "docs/bazis/working_library/orders/"
            f"{project_id}/{project_id}_RESULT.json"
        )
        confirmed_missing = len(
            (result.get("estimate", {}).get("procurement", {})
             .get("missing") or [])
        )
        purchase.append({
            "project_id": project_id,
            "missing_confirmed": confirmed_missing,
            "missing_alternative": row["missing"],
            "client_price_available": row["client_price_available"],
            "purchase_alternative": row["purchase_alternative"],
        })
    reconciliation = _load(
        "docs/bazis/working_library"
        "/REAL_RECONCILIATION_2026-12-16.json"
    )
    cost = []
    for project in reconciliation["projects"]:
        delta = project["financial"]["total_delta"]
        original = project["financial"]["original_total"]
        cost.append({
            "project_id": project["project_id"],
            "diagnostic_delta": delta,
            "relative": round(delta / original, 4) if original else None,
            "within_5_percent": bool(
                original and abs(delta / original) <= 0.05
            ),
        })
    kp = _load(
        "docs/bazis/working_library/orders/E2E-01"
        "/KP_IMAGE_MATCH_2026-12-16.json"
    )
    status = {
        "generated_for": "integration/bazis-order-pipeline",
        "recognition": recognition,
        "purchase": purchase,
        "cost": cost,
        "first_kp": {
            "images_match": kp["all_images_match"],
            "prices_match": kp["all_prices_match"],
        },
        "overall_complete": False,
        "blocking": [
            "расширение независимого bbox-эталона реальных листов",
            "реальный счётный F1 дверей 0,760 (модули 1,000, ящики 1,000) "
            "требует улучшения/проверки",
            "подтверждённые цены поставщика для 5–9 missing-позиций "
            "(альтернативные цены не разблокируют КП)",
            "сопоставимый состав/исходные конструкции для отклонения ≤5 %",
        ],
    }
    target = (
        ROOT / "docs/bazis"
        / "ACCEPTANCE_STATUS_2026-12-16.json"
    )
    target.write_text(
        json.dumps(status, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(status, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
