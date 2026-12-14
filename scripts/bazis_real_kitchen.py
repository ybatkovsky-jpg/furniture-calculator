"""Сборка и сверка REAL-KITCHEN-02 существующим ядром.

Не новый калькулятор: строит дерево/деталировку, вызывает `tier_estimate`,
сравнивает с обезличенной сводкой исходного PRO100 и пишет геометрию для
Blender. Историческая стоимость не используется как цель расчёта.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_blender_geometry import (  # noqa: E402
    build_blender_geometry,
    validate_geometry_against_tree,
)
from app.services.bazis_real_kitchen import (  # noqa: E402
    MODULES,
    RECONSTRUCTION_ASSUMPTIONS,
    build_real_kitchen_context_tree,
    build_real_kitchen_tree,
    estimate_real_kitchen,
    build_project_story_materials,
    real_kitchen_spec,
)
from app.services.bazis_tier_estimate import panel_role  # noqa: E402
from app.services.pricing_policy import load_policy_from_sqlite  # noqa: E402
from app.services.variant_catalog import load_catalog  # noqa: E402


def _area(panel: dict) -> float:
    return (
        float(panel.get("length_mm") or 0)
        * float(panel.get("width_mm") or 0)
        * float(panel.get("quantity") or 0)
        / 1_000_000
    )


def _panel_metrics(spec) -> dict:
    panels = spec.products[0].get("panels") or []
    roles: dict[str, dict] = defaultdict(lambda: {"count": 0, "area_m2": 0.0})
    by_thickness: dict[str, dict] = defaultdict(
        lambda: {"count": 0, "area_m2": 0.0}
    )
    for panel in panels:
        role = panel_role(str(panel.get("material") or "")) or "other"
        roles[role]["count"] += 1
        roles[role]["area_m2"] += _area(panel)
        key = f"{float(panel.get('thickness_mm') or 0):g}"
        by_thickness[key]["count"] += 1
        by_thickness[key]["area_m2"] += _area(panel)
    return {
        "panel_count": len(panels),
        "area_m2": round(sum(_area(p) for p in panels), 4),
        "by_role": {
            key: {"count": value["count"],
                  "area_m2": round(value["area_m2"], 4)}
            for key, value in roles.items()
        },
        "by_thickness_mm": {
            key: {"count": value["count"],
                  "area_m2": round(value["area_m2"], 4)}
            for key, value in by_thickness.items()
        },
        "hardware": [
            {
                "name": row.get("name"),
                "quantity": row.get("quantity"),
                "unit": row.get("unit"),
                "source": row.get("source"),
            }
            for row in spec.products[0].get("extra_materials") or []
        ],
    }


def _merge_geometry(billable: dict, context: dict) -> dict:
    merged = dict(billable)
    merged["panels"] = list(billable.get("panels") or []) + list(
        context.get("panels") or []
    )
    merged["hardware_proxies"] = list(billable.get("hardware_proxies") or []) + list(
        context.get("hardware_proxies") or []
    )
    merged["factory_systems"] = list(billable.get("factory_systems") or [])
    merged["profiles"] = list(billable.get("profiles") or [])
    merged["skipped"] = list(billable.get("skipped") or []) + list(
        context.get("skipped") or []
    )
    summary = dict(billable.get("summary") or {})
    summary["panels"] = len(merged["panels"])
    summary["hardware_proxies"] = len(merged["hardware_proxies"])
    summary["context_panels"] = sum(
        1 for panel in merged["panels"] if panel.get("decorative_context")
    )
    summary["context_materials"] = sorted({
        str((panel.get("material") or {}).get("price_material") or "")
        for panel in merged["panels"]
        if panel.get("decorative_context")
    })
    merged["summary"] = summary
    merged["context_objects"] = [
        {
            "id": panel.get("id"),
            "name": panel.get("name"),
            "note": panel.get("context_note"),
            "article": (panel.get("material") or {}).get("article"),
            "decor_code": (panel.get("material") or {}).get("decor_code"),
        }
        for panel in merged["panels"]
        if panel.get("decorative_context")
    ]
    return merged


def _cutting(estimate: dict) -> dict:
    sheets = []
    for line in estimate.get("procurement", {}).get("lines") or []:
        if line.get("quantity_basis") == "geometric_sheet_nesting":
            sheets.append({
                "name": line.get("price_name"),
                "sheets": line.get("quantity"),
                "unit": line.get("unit"),
                "article": line.get("article"),
                "price_item_id": line.get("price_item_id"),
            })
    return {"sheet_lines": sheets}


def compare_with_source(model: dict, source: dict, estimate: dict) -> dict:
    details = source.get("details") or {}
    body = model.get("by_thickness_mm") or {}
    model_16 = body.get("16", {})
    model_19 = body.get("19", {})
    return {
        "modules": {
            "model": len(MODULES),
            "source_visible_confirmed_note": (
                "5 подтверждённых менеджером + T1/U3/L4 по полной визуализации"
            ),
        },
        "panels": {
            "source_furniture_units": details.get("furniture_units"),
            "source_body_ge16_units": details.get("body_ge16_units"),
            "source_16mm_units": (details.get("by_thickness_mm") or {})
            .get("16", {}).get("units"),
            "source_19mm_units": (details.get("by_thickness_mm") or {})
            .get("19", {}).get("units"),
            "model_total": model.get("panel_count"),
            "model_16mm": model_16,
            "model_19mm": model_19,
        },
        "hardware": {
            "source": source.get("hardware"),
            "model": model.get("hardware"),
        },
        "cutting": {
            "model": _cutting(estimate),
            "source_economics_nesting": source.get("historical_nesting"),
        },
        "cost": {
            "source_historical": (source.get("historical") or {}).get(
                "commercial_offer_2006_06_29"
            ),
            "model_known_purchase": estimate.get("financial", {}).get(
                "purchase_known"
            ),
            "model_diagnostic_total": estimate.get("financial", {}).get(
                "final_cash"
            ),
            "model_client_price": estimate.get("client_price"),
            "model_missing_count": len(estimate.get("missing") or []),
            "model_missing_unique_groups": len({
                (item.get("source"), item.get("reason"))
                for item in estimate.get("missing") or []
            }),
            "note": (
                "Историческая стоимость не является целью; сравнение полной "
                "цены некорректно, пока текущий прайс не покрывает фасады "
                "19 мм, FIRMAX, кромку LAMARTY и часть фурнитуры."
            ),
        },
    }


def render_markdown(summary: dict) -> str:
    model = summary["model_metrics"]
    source = summary["source_inventory"]
    details = source["details"]
    comparison = summary["comparison"]
    cost = comparison["cost"]
    model_hardware_units = sum(
        float(row.get("quantity") or 0) for row in model.get("hardware", [])
    )
    lines = [
        "# REAL-KITCHEN-02: реконструкция и сверка с исходным проектом",
        "",
        "**Дата:** 2026-12-14 · **Ветка:** `integration/bazis-order-pipeline`",
        "**Рабочая БД и финансовая политика не изменялись.** "
        "Историческая стоимость не использовалась для подгонки.",
        "",
        "## 1. Компоновка",
        "",
        f"Модулей в реконструкции: **{summary['module_count']}**. "
        "Подтверждённые менеджером U1/U2/L1/L2 сохранены; L3 уточнена "
        "по коробам Tandem (526 мм), T1/U3/L4 добавлены по полной "
        "визуализации КП. Все допущения — в разделе 5.",
        "",
        "| Модуль | Назначение | Ш×В×Г, мм | Двери | Ящики | Основание |",
        "|---|---|---|---:|---:|---|",
    ]
    for module in summary["modules"]:
        lines.append(
            f"| {module['key']} | {module['name']} | "
            f"{module['width_mm']:g}×{module['height_mm']:g}×"
            f"{module['depth_mm']:g} | {module['doors']} | "
            f"{module['drawers']} | {module['evidence']} |"
        )
    lines += [
        "",
        "## 2. Состав и деталировка",
        "",
        "| Показатель | Исходный PRO100 | Реконструкция |",
        "|---|---:|---:|",
        f"| Мебельные панели, шт | {details['furniture_units']:g} | "
        f"{model['panel_count']} (включая стекло; без декоративного контекста) |",
        f"| Панели корпуса/фасада ≥16 мм, шт | "
        f"{details['body_ge16_units']:g} | "
        f"{model['by_thickness_mm'].get('16', {}).get('count', 0) + model['by_thickness_mm'].get('19', {}).get('count', 0)} "
        "(16+19 мм) |",
        f"| 16-мм панели, шт / м² | "
        f"{details['by_thickness_mm'].get('16', {}).get('units', 0):g} / "
        f"{details['by_thickness_mm'].get('16', {}).get('area_m2', 0):.3f} | "
        f"{model['by_thickness_mm'].get('16', {}).get('count', 0)} / "
        f"{model['by_thickness_mm'].get('16', {}).get('area_m2', 0):.3f} |",
        f"| 19-мм фасады, шт / м² | "
        f"{details['by_thickness_mm'].get('19', {}).get('units', 0):g} / "
        f"{details['by_thickness_mm'].get('19', {}).get('area_m2', 0):.3f} | "
        f"{model['by_thickness_mm'].get('19', {}).get('count', 0)} / "
        f"{model['by_thickness_mm'].get('19', {}).get('area_m2', 0):.3f} |",
        f"| ХДФ/ДВП, шт | {details['hdf_units']:g} | "
        f"{model['by_role'].get('hdf', {}).get('count', 0)} |",
        "",
        "Реконструкция не включает все внутренние детали исходного проекта: "
        "её панельный состав моделирует 8 модулей, а PRO100 содержит ещё "
        "внутреннее наполнение и детали, не привязанные к модулям. "
        "Это показано как расхождение, а не скрыто нулями.",
        "",
        "## 3. Фурнитура",
        "",
        f"Исходный `elements.txt`: **{source['hardware']['positions']} позиций / "
        f"{source['hardware']['units']:g} единиц**. "
        f"В реконструкции: **{len(model.get('hardware', []))} позиций / "
        f"{model_hardware_units:g} единиц** — те же строки плюс 4 короба "
        "ящиков из КП (в elements.txt они не перечислены). "
        "Ключевые: 27 петель (15 + 12), 1 подъёмник AVENTOS HK-XS, "
        "24 ножки, 4 короба, 2 ручки. Реконструкция использует те же "
        "позиции из исходного проекта; совместимость и цена не выдумываются.",
        "",
        "## 4. Раскрой и стоимость",
        "",
        f"Известная закупка по действующему прайсу: **"
        f"{cost['model_known_purchase']} ₽**; позиций без цены/подтверждения: "
        f"**{cost['model_missing_count']}** строк "
        f"({cost['model_missing_unique_groups']} уникальных потребностей). "
        f"Диагностический итог: **{cost['model_diagnostic_total']} ₽**; "
        f"цена клиенту: `{cost['model_client_price']['status']}`.",
        "",
        "Исторические ориентиры: КП 29.06 — **446 200 ₽ наличными / "
        "491 000 ₽ безнал** (без столешницы, мойки, смесителя и техники); "
        "лист `P118` рабочей книги — 421 495 / 476 289,35 ₽; старый расчёт — "
        "393 060 / 444 157,80 ₽. Это разные исторические сценарии; "
        "полная цена реконструкции не сравнивается с ними, пока в текущем "
        "прайсе нет 19-мм EVOGLOSS, FIRMAX и цены кромки LAMARTY.",
        "",
        "Раскрой из существующего ядра:",
        "",
        "```json",
        json.dumps(comparison["cutting"]["model"], ensure_ascii=False, indent=1),
        "```",
        "",
        "Исходная сводка раскроя (`economics.json`): 8 листов "
        "(ЛДСП 5, ХДФ 2, МДФ 1), занято 27,61 м²; один неразмещённый "
        "элемент МДФ 95×2820. Сводка хранится в `source_inventory.json`.",
        "",
        "## 5. Допущения и ограничения",
        "",
    ]
    lines += [f"- {item}" for item in summary["assumptions"]]
    lines += [
        "",
        "Геометрия для визуализации: "
        f"`{summary['artifacts']['geometry']}` (временный артефакт, не в Git). "
        "В ней мебель и отдельно помеченный декоративный контекст "
        "(техника, столешница, фартук).",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--source-inventory", type=Path, default=ROOT / "docs" / "bazis"
        / "real_kitchen_02" / "source_inventory.json",
    )
    parser.add_argument(
        "--report-json", type=Path, default=None,
    )
    parser.add_argument(
        "--report-md", type=Path, default=None,
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    catalog = load_catalog(args.db)
    policy = load_policy_from_sqlite(args.db)
    tree = build_real_kitchen_tree()
    spec = real_kitchen_spec()
    context_tree = build_real_kitchen_context_tree()
    billable_geometry = build_blender_geometry(tree, priced_spec=spec)
    context_geometry = build_blender_geometry(context_tree)
    billable_errors = validate_geometry_against_tree(billable_geometry, tree)
    context_errors = validate_geometry_against_tree(context_geometry, context_tree)
    billable_geometry["summary"]["bounds_validation_errors"] = len(billable_errors)
    context_geometry["summary"]["bounds_validation_errors"] = len(context_errors)
    geometry = _merge_geometry(billable_geometry, context_geometry)
    geometry["summary"]["bounds_validation_errors"] = (
        len(billable_errors) + len(context_errors)
    )
    estimate = estimate_real_kitchen(catalog, policy)
    metrics = _panel_metrics(spec)
    source = json.loads(args.source_inventory.read_text(encoding="utf-8"))
    summary = {
        "project": "REAL-KITCHEN-02",
        "reconstruction": True,
        "policy": {
            "version": policy.version, "source": policy.source,
            "policy_status": policy.policy_status,
        },
        "module_count": len(MODULES),
        "modules": build_project_story_materials(source)["modules"],
        "assumptions": list(RECONSTRUCTION_ASSUMPTIONS),
        "model_metrics": metrics,
        "source_inventory": source,
        "estimate": {
            "financial": estimate.get("financial"),
            "complete": estimate.get("complete"),
            "client_price": estimate.get("client_price"),
            "missing": estimate.get("missing"),
            "unverified_quantities": estimate.get("unverified_quantities"),
            "lines": estimate.get("procurement", {}).get("lines"),
            "selections": estimate.get("selections"),
        },
        "comparison": compare_with_source(metrics, source, estimate),
        "artifacts": {
            "tree": str(args.out_dir / "real_kitchen_tree.json"),
            "spec": str(args.out_dir / "real_kitchen_spec.json"),
            "geometry": str(args.out_dir / "real_kitchen_geometry.json"),
            "estimate": str(args.out_dir / "real_kitchen_estimate.json"),
            "summary": str(args.out_dir / "real_kitchen_summary.json"),
        },
    }
    (args.out_dir / "real_kitchen_tree.json").write_text(
        json.dumps(tree, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out_dir / "real_kitchen_spec.json").write_text(
        json.dumps(spec.as_dict(), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out_dir / "real_kitchen_geometry.json").write_text(
        json.dumps(geometry, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out_dir / "real_kitchen_estimate.json").write_text(
        json.dumps(estimate, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    (args.out_dir / "real_kitchen_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    if args.report_json:
        args.report_json.parent.mkdir(parents=True, exist_ok=True)
        args.report_json.write_text(
            json.dumps(summary, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(render_markdown(summary), encoding="utf-8")
    print(json.dumps({
        "modules": summary["module_count"],
        "panels": metrics["panel_count"],
        "area_m2": metrics["area_m2"],
        "by_role": metrics["by_role"],
        "geometry": geometry["summary"],
        "purchase_known": estimate.get("financial", {}).get("purchase_known"),
        "missing": len(estimate.get("missing") or []),
        "client_price": (estimate.get("client_price") or {}).get("status"),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
