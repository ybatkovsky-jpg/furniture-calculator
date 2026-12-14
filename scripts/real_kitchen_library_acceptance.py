"""Карточки приёмки, кандидаты библиотеки и диагностическая сборка B."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
    load_detail_registry,
)
from app.services.bazis_real_kitchen_b import (
    assemble_diagnostic_contour_b,
    compare_b_with_a,
)
from app.services.bazis_real_kitchen_library_review import (
    acceptance_cards,
    library_candidates,
    pending_manifest,
)
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.pricing_policy import load_policy_from_sqlite


def _render_cards(cards: list[dict], candidates: list[dict]) -> str:
    lines = [
        "# REAL-KITCHEN-02: карточки технологической приёмки библиотеки БАЗИС",
        "",
        (
            "Пять ранее испытанных конструкций: диагностический PASS, "
            "`production_verified=false`. Решение принимает технолог."
        ),
        "",
        "| Конструкция | Тип | Исходник SHA-256 | Размер после resize | Панелей | Статус |",
        "|---|---|---|---|---:|---|",
    ]
    for card in cards:
        dims = card.get("measured_mm") or {}
        size = "×".join(
            f"{dims.get(axis, '?')}" for axis in ("width", "height", "depth")
        )
        lines.append(
            f"| {card['id']} | {card['library_type']} | "
            f"`{card.get('source_sha256') or '—'}` | {size} | "
            f"{card['panel_count']} | {card['status']} |"
        )
    lines += [
        "",
        "## Что должен проверить технолог",
        "",
        "- соединения и стяжки после изменения размера;",
        "- сверловку и пазы; кромку (толщина, ширина, стороны);",
        "- текстуру/направление рисунка и зазоры;",
        "- готовые системы ящиков (подбор типоразмера, не растяжение);",
        "- количество и положение крепежа/петель.",
        "",
        "## Кандидаты под подтверждённые размеры REAL-KITCHEN-02",
        "",
        "| Модуль | Тип | Цель, мм | Кандидат | Номинал, мм | Отличие, мм | SHA-256 |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in candidates:
        for candidate in item.get("candidates") or []:
            nominal = candidate.get("nominal_mm") or {}
            target = item.get("target_mm") or {}
            delta = candidate.get("delta_mm") or {}
            lines.append(
                f"| {item['module_id']} | {item['type']} | "
                f"{target.get('width')}×{target.get('height')}×{target.get('depth')} | "
                f"{candidate['name']} | "
                f"{nominal.get('width')}×{nominal.get('height')}×{nominal.get('depth')} | "
                f"{delta.get('width')}/{delta.get('height')}/{delta.get('depth')} | "
                f"`{candidate.get('source_sha256') or '—'}` |"
            )
    lines += [
        "",
        (
            "Reviewed-манифест: `reviewed_modules_pending_2026-12-15.json`. "
            "Все строки `pending_review`; selector не примет их до "
            "фактической подписи технолога (`reviewed_by`, `evidence`, "
            "`measured_mm`)."
        ),
        "",
    ]
    return "\n".join(lines)


def _render_comparison(comparison: dict) -> str:
    return "\n".join([
        "# REAL-KITCHEN-02: сопоставление контура A и библиотечного B",
        "",
        (
            "B — диагностическая сборка из пяти проверенных resize-выгрузок "
            "библиотечных конструкций; `production_verified=false`."
        ),
        "",
        "| Показатель | A (PRO100) | B (библиотека) |",
        "|---|---:|---:|",
        f"| Панелей | {comparison['A']['panels']} | {comparison['B']['panels']} |",
        (
            f"| Известная закупка, ₽ | {comparison['A']['purchase_known']} | "
            f"{comparison['B']['purchase_known']} |"
        ),
        f"| Совпало размеров, шт | — | {comparison['dimensions']['exact_size_matches_A_units']} |",
        f"| Не совпало панелей B | — | {comparison['dimensions']['B_unmatched_units']} |",
        "",
        "## Роли A",
        "",
        "```json",
        json.dumps(comparison["A"]["role_counts"], ensure_ascii=False, indent=1),
        "```",
        "",
        "## Роли B",
        "",
        "```json",
        json.dumps(comparison["B"]["role_counts"], ensure_ascii=False, indent=1),
        "```",
        "",
        comparison["note"],
        "",
    ])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "furniture.db")
    parser.add_argument(
        "--out-dir", type=Path,
        default=ROOT / "docs" / "bazis" / "real_kitchen_02",
    )
    args = parser.parse_args()
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    cards = acceptance_cards()
    candidates = library_candidates()
    manifest = pending_manifest(candidates)
    (out / "TECH_ACCEPTANCE_CARDS_2026-12-15.json").write_text(
        json.dumps({"project": "REAL-KITCHEN-02", "cards": cards},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (out / "LIBRARY_CANDIDATES_REAL_KITCHEN_02.json").write_text(
        json.dumps({"project": "REAL-KITCHEN-02",
                    "candidates": candidates},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (out / "reviewed_modules_pending_2026-12-15.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (out / "TECH_ACCEPTANCE_CARDS_2026-12-15.md").write_text(
        _render_cards(cards, candidates), encoding="utf-8",
    )
    catalog = load_project_catalog(args.db)
    policy = load_policy_from_sqlite(args.db)
    identities = build_material_identities(catalog)
    registry = load_detail_registry()
    a = estimate_contour_a(
        catalog, policy, matches=identities["matches"]
    )
    b = assemble_diagnostic_contour_b(catalog, policy)
    (out / "CONTOUR_B_ASSEMBLY_2026-12-15.json").write_text(
        json.dumps(b, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    comparison = compare_b_with_a(b, registry, a)
    (out / "CONTOUR_B_COMPARISON_2026-12-15.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (out / "CONTOUR_B_COMPARISON_2026-12-15.md").write_text(
        _render_comparison(comparison), encoding="utf-8",
    )
    print(json.dumps({
        "cards": len(cards),
        "candidates": sum(len(item["candidates"]) for item in candidates),
        "pending_manifest_modules": len(manifest["modules"]),
        "B_panels": b["panel_count"],
        "B_known_purchase": b["financial"]["purchase_known"],
        "B_matched_sizes": comparison["dimensions"]["exact_size_matches_A_units"],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
