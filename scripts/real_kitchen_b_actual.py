"""Собрать фактическую B-реконструкцию REAL-KITCHEN-02 из B3D-результатов.

Читает локальные outbox-результаты шлюза БАЗИС, сохраняет панели и SHA-256
адаптированных файлов, строит сравнение с PRO100 и SVG-проекции фактической
геометрии. Библиотечные оригиналы не изменяются.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_real_kitchen import (
    MODULES,
    build_real_kitchen_tree,
)
from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
)
from app.services.bazis_real_kitchen_b import (
    assemble_diagnostic_contour_b,
)
from app.services.bazis_real_kitchen_b_actual import (
    compare_actual,
    connect_c_to_actual_b,
    svg_panel_view,
)
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.pricing_policy import coerce_policy

INDEX = ROOT / "docs" / "bazis" / "B3D_INDEX.csv"
LIBRARY_ROOT = Path(r"D:\BazisMebel")
OUTBOX = Path(r"C:\Users\Public\BazisAcceptanceGateway\outbox")
OUTPUT = ROOT / "docs" / "bazis" / "real_kitchen_02"
IMAGES = OUTPUT / "b_acceptance"

PLAN = [
    {
        "id": "T1", "purpose": "tall_fridge",
        "source_name": "ШП2540х550х700-СП8-Шкаф-2Д-1Д",
        "job": "a22191b5e33a404292a31665219638c9", "object_id": "T1_body600",
        "file": "T1_body600.b3d",
        "adaptations": ["height -70", "depth +50 (корпус 600)"],
    },
    {
        "id": "U1", "purpose": "upper_glass",
        "source_name": "ШВ720х300х700-СП8-УП-1Д-лв",
        "job": "d1479618f80d47d5a3fcd42140e4613e", "object_id": "U1_s1",
        "file": "U1_s1.b3d",
        "adaptations": ["depth +50 (корпус 350)"],
    },
    {
        "id": "U2", "purpose": "upper_glass",
        "source_name": "ШВ720х300х900-СП8-УП-1Д-лв",
        "job": "d1479618f80d47d5a3fcd42140e4613e", "object_id": "U2_s1",
        "file": "U2_s1.b3d",
        "adaptations": ["depth +50 (корпус 350)"],
    },
    {
        "id": "U3", "purpose": "upper",
        "source_name": "ШВ720х300х900-СП8-2Д-1П",
        "job": "a22191b5e33a404292a31665219638c9", "object_id": "U3_body350",
        "file": "U3_body350.b3d",
        "adaptations": [
            "ширина +200", "глубина +4 и +46 (корпус 350)",
            "3 двери из PRO100 заменены библиотечными 2 дверями",
        ],
    },
    {
        "id": "L1", "purpose": "lower",
        "source_name": "ШН720х550х700-СП8-МВ-2Д",
        "job": "08d96b329a0c405abebd283eb7672c11", "object_id": "L1_s1",
        "file": "L1_s1.b3d",
        "adaptations": ["depth +10 (корпус 560)"],
    },
    {
        "id": "L2", "purpose": "lower_oven",
        "source_name": "ШН720х550х800-СП8-2Д-1П",
        "job": "d51fb77d55ee4b2d85c7fdea1e981093", "object_id": "L2_base",
        "file": "L2_base.b3d",
        "adaptations": [
            "depth +10 (корпус 560)",
            "нет библиотечной 800-базы с нишей духовки; взята 2-дверная база",
        ],
    },
    {
        "id": "L3", "purpose": "lower_drawers",
        "source_name": "ШН720х550х600-СП8-Ящики-4ящ",
        "job": "f9602284281245189f7c25301a4d1b5c", "object_id": None,
        "file": None,
        "adaptations": [
            ("4 ящика сохранены; глубина корпуса 550 вместо 560 — "
            "factory drawer system нельзя растягивать"),
        ],
    },
    {
        "id": "L4", "purpose": "lower_sink",
        "source_name": "ШН720х550х800-СП8-2Д-мойка",
        "job": "f5677d649f5544acbec2050b643b29c9", "object_id": "L4_s2",
        "file": "L4_s2.b3d",
        "adaptations": ["depth +10 (корпус 560)", "ширина +200"],
    },
]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _index_rows() -> dict[str, dict]:
    with INDEX.open(encoding="utf-8-sig", newline="") as handle:
        return {row["name"]: row for row in csv.DictReader(handle)}


def _objects(job_id: str, object_id: str | None) -> tuple[list[dict], dict]:
    data = _read_json(OUTBOX / f"{job_id}.json")
    if data.get("batch"):
        for item in data["batch"]:
            if item.get("id") == object_id:
                objects = [
                    obj for obj in item.get("objects") or []
                    if obj.get("thickness") is not None
                ]
                return objects, item
        raise KeyError(f"{object_id} not in job {job_id}")
    objects = [
        obj for obj in data.get("objects") or []
        if obj.get("thickness") is not None
    ]
    return objects, data


def _panel(obj: dict) -> dict:
    return {
        "name": obj.get("name"),
        "material": obj.get("material"),
        "w": obj.get("w"),
        "h": obj.get("h"),
        "t": obj.get("thickness"),
        "bounds_mm": obj.get("bounds_mm"),
    }


def _body_dims(panels: list[dict], module_id: str) -> tuple[dict, dict]:
    all_bounds = [p["bounds_mm"] for p in panels if p.get("bounds_mm")]
    lo = [min(b["min"][i] for b in all_bounds) for i in range(3)]
    hi = [max(b["max"][i] for b in all_bounds) for i in range(3)]
    model_mm = {
        "width": round(hi[0] - lo[0], 2),
        "height": round(hi[1] - lo[1], 2),
        "depth": round(hi[2] - lo[2], 2),
    }
    side_depth = None
    for panel in panels:
        name = str(panel.get("name") or "").casefold()
        if "бок" in name and panel.get("w"):
            side_depth = round(float(panel["w"]), 2)
            break
    height = model_mm["height"]
    counter = sum(
        float(p.get("t") or 0) for p in panels
        if "столешница" in str(p.get("name") or "").casefold()
    )
    if counter:
        height = round(height - counter, 2)
    body = {
        "width": model_mm["width"],
        "height": height,
        "depth": side_depth if side_depth is not None else model_mm["depth"],
    }
    return model_mm, body


def collect() -> dict:
    index = _index_rows()
    targets = {m.key: m for m in MODULES}
    modules: list[dict] = []
    for entry in PLAN:
        module_id = entry["id"]
        row = index[entry["source_name"]]
        source_path = LIBRARY_ROOT / row["path"]
        if entry["file"]:
            adapted_path = Path(
                r"C:\Users\Public\BazisAcceptanceGateway\output"
            ) / entry["file"]
            adapted_sha = _sha(adapted_path)
        else:
            adapted_path = source_path
            adapted_sha = _sha(source_path)
        raw_objects, _gateway = _objects(entry["job"], entry["object_id"])
        panels = [_panel(obj) for obj in raw_objects]
        model_mm, body_mm = _body_dims(panels, module_id)
        target = targets[module_id]
        modules.append({
            "id": module_id,
            "real_module_id": module_id,
            "construction_id": f"library:{entry['source_name']}",
            "purpose": entry["purpose"],
            "source_name": entry["source_name"],
            "source_file": row["path"],
            "source_sha256": _sha(source_path),
            "adapted_file": str(adapted_path),
            "adapted_sha256": adapted_sha,
            "adaptations": entry["adaptations"],
            "target_mm": {
                "width": target.width_mm,
                "height": target.height_mm,
                "depth": target.depth_mm,
            },
            "actual_mm": body_mm,
            "model_bounds_mm": model_mm,
            "gateway_job": entry["job"],
            "gateway_object": entry["object_id"],
            "panel_count": len(panels),
            "panels": panels,
        })

    manifest = {
        "project": "REAL-KITCHEN-02",
        "contour": "B_actual",
        "production_verified": False,
        "source": "адаптированные B3D БАЗИС через локальный шлюз",
        "modules": modules,
    }
    compare = compare_actual(manifest, build_real_kitchen_tree())
    IMAGES.mkdir(parents=True, exist_ok=True)
    for row, module in zip(compare["modules"], modules):
        for view in ("front_external", "front_internal", "side_internal"):
            svg = svg_panel_view(module, view=view)
            name = f"{module['id']}_{view}.svg"
            (IMAGES / name).write_text(svg, encoding="utf-8")
        row["images"] = {
            view: f"b_acceptance/{row['id']}_{view}.svg"
            for view in ("front_external", "front_internal", "side_internal")
        }
    compare["manifest_file"] = "B_ACTUAL_MODULES_2026-12-15.json"
    (OUTPUT / "B_ACTUAL_MODULES_2026-12-15.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    from app.services.bazis_real_kitchen_c import (
        load_recognition,
        normalize_modules,
    )

    handoff = connect_c_to_actual_b(
        normalize_modules(load_recognition()),
        manifest,
        compare,
    )
    (OUTPUT / "C_ACTUAL_B_HANDOFF_2026-12-15.json").write_text(
        json.dumps(handoff, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    compare["handoff_file"] = "C_ACTUAL_B_HANDOFF_2026-12-15.json"
    return {"manifest": manifest, "compare": compare}


def write_estimate(manifest: dict) -> dict:

    catalog = load_project_catalog()
    policy = coerce_policy(None)
    actual_b = assemble_diagnostic_contour_b(
        catalog, policy, bundle=manifest, job_id="real-kitchen-02-b-actual",
    )
    actual_b["source"] = "фактические адаптированные B3D-модули"
    actual_b["production_verified"] = False
    identities = build_material_identities(catalog)
    a = estimate_contour_a(
        catalog, policy, matches=identities["matches"],
        job_id="real-kitchen-02-a-control",
    )
    (OUTPUT / "B_ACTUAL_ESTIMATE_2026-12-15.json").write_text(
        json.dumps(
            actual_b, ensure_ascii=False, indent=1, default=str
        ), encoding="utf-8"
    )
    return {
        "A_purchase_known": a["financial"]["purchase_known"],
        "B_actual_purchase_known": actual_b["financial"]["purchase_known"],
        "B_actual_panels": actual_b.get("panel_count"),
        "B_actual_missing": len(actual_b.get("missing") or []),
        "A_final_cash": a["financial"]["final_cash"],
        "B_actual_final_cash": actual_b["financial"]["final_cash"],
    }


def main() -> None:
    result = collect()
    compare = result["compare"]
    (OUTPUT / "B_ACTUAL_COMPARISON_2026-12-15.json").write_text(
        json.dumps(compare, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    summary = write_estimate(result["manifest"])
    lines = [
        "# REAL-KITCHEN-02: фактическая сборка B из библиотечных модулей БАЗИС",
        "",
        "Это не производственная приёмка и не подтверждение технолога.",
        "Сравнение выполнено по фактическим панелям B3D и объектам PRO100.",
        "",
        "| Модуль | Целевой размер | Фактический корпус | Модель B3D | Статус |",
        "|---|---|---|---|---|",
    ]
    for row in compare["modules"]:
        t = row["target_mm"] or {}
        a = row["actual_mm"] or {}
        lines.append(
            f"| {row['id']} | {t.get('width')}×{t.get('height')}×{t.get('depth')} | "
            f"{a.get('width')}×{a.get('height')}×{a.get('depth')} | "
            f"{row['adapted_file']} | {row['status']} |"
        )
    lines += ["", "## Расхождения по модулям", ""]
    for row in compare["modules"]:
        lines.append(f"### {row['id']} — {row['purpose']}")
        lines.append(f"- источник: `{row['source_name']}`")
        lines.append(
            f"- целевой размер: {row['target_mm']}; корпус B: {row['actual_mm']}; "
            f"габарит модели: см. JSON"
        )
        if not row["discrepancies"]:
            lines.append("- явных расхождений состава не найдено")
        for item in row["discrepancies"]:
            lines.append(
                f"- **{item['severity']} / {item['code']}**: {item['message']} "
                f"(ожидалось {item['expected']}, факт {item['actual']})"
            )
        lines.append(
            "- изображения: "
            + ", ".join(
                f"[{view}]({path})" for view, path in row["images"].items()
            )
        )
        lines.append("")
    lines += [
        "## Итог B",
        "",
        f"- панелей в фактической сборке: **{summary['B_actual_panels']}**;",
        f"- известная закупка B: **{summary['B_actual_purchase_known']} ₽**;",
        f"- диагностический итог B: **{summary['B_actual_final_cash']} ₽**;",
        f"- позиций без цены: {summary['B_actual_missing']};",
        (f"- контроль A: закупка {summary['A_purchase_known']} ₽, "
        f"итог {summary['A_final_cash']} ₽."),
        "",
        ("B нельзя использовать как цену клиенту: часть модулей не воспроизводит "
        "витрины, пенал, нишу духовки и внутренние полки PRO100."),
    ]
    (OUTPUT / "B_ACTUAL_COMPARISON_2026-12-15.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "modules": len(compare["modules"]),
        "blocked": compare["summary"]["blocked"],
        "images": len(list(IMAGES.glob("*.svg"))),
        **summary,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
