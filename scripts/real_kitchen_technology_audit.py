"""Аудит штатной сверловки, пазов, кромок и соединений восьми модулей."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_working_library import LIBRARY_DIR

RAW = LIBRARY_DIR / "raw" / "final_all_modules.json"
OUT_JSON = LIBRARY_DIR / "TECHNOLOGY_AUDIT_2026-12-15.json"
OUT_MD = LIBRARY_DIR / "TECHNOLOGY_AUDIT_2026-12-15.md"
MODULE_ORDER = ("L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1")


def main() -> int:
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    modules = {}
    for module_id in MODULE_ORDER:
        panels = raw["items"][module_id]["panels"]
        holes = [hole for panel in panels for hole in panel.get("holes", [])]
        cuts = [cut for panel in panels for cut in panel.get("cuts", [])]
        butts = [butt for panel in panels for butt in panel.get("butts", [])]
        groove_panels = [
            panel.get("name") for panel in panels
            if any(
                str(cut.get("sign") or cut.get("name") or "").startswith("П4х8х16")
                for cut in panel.get("cuts", [])
            )
        ]
        modules[module_id] = {
            "panels": len(panels),
            "holes": len(holes),
            "hole_diameters": sorted({
                round(float(hole.get("diameter") or 0), 2) for hole in holes
            }),
            "holes_unassigned": sum(
                int(panel.get("unassigned_holes") or 0) for panel in panels
            ),
            "connected_fasteners": sum(
                int(panel.get("connected_fasteners") or 0) for panel in panels
            ),
            "cuts": len(cuts),
            "groove_panels": groove_panels,
            "butts": len(butts),
            "edge_overhang_values": sorted({
                round(float(butt.get("overhang") or 0), 4) for butt in butts
            }),
            "edge_allowance_values": sorted({
                round(float(butt.get("allowance") or 0), 4) for butt in butts
            }),
            "panels_use_in_cnc": sum(
                1 for panel in panels if panel.get("use_in_cnc") is True
            ),
            "panels_with_params": sum(
                1 for panel in panels if panel.get("has_params") is True
            ),
        }
    totals = {
        "modules": len(modules),
        "panels": sum(item["panels"] for item in modules.values()),
        "holes": sum(item["holes"] for item in modules.values()),
        "cuts": sum(item["cuts"] for item in modules.values()),
        "edge_overhang_nonzero": sum(
            bool(value)
            for item in modules.values()
            for value in item["edge_overhang_values"]
        ),
        "edge_allowance_nonzero": sum(
            bool(value)
            for item in modules.values()
            for value in item["edge_allowance_values"]
        ),
        "holes_unassigned_non_glass": sum(
            int(panel.get("unassigned_holes") or 0)
            for module_id in MODULE_ORDER
            for panel in raw["items"][module_id]["panels"]
            if "Gls/" not in str(panel.get("material") or "")
        ),
    }
    payload = {
        "project": "REAL-KITCHEN-02",
        "audited_at": datetime.now(UTC).isoformat(),
        "method": {
            "drilling": (
                "Штатный путь БАЗИС 2022.12: "
                "Panel.FindConnectedFasteners() → TFastener.Holes → "
                "TFastener.ToGlobal(); Panel.Holes в этой версии отсутствует."
            ),
            "grooves": "Panel.Cuts[].Name/Sign/Trajectory/Contour",
            "edges": "Panel.Butts[].Overhung и Allowance",
            "connections": "Panel.FindConnectedFasteners()",
            "automatic_fastener_placement": (
                "Глава 27 руководства БАЗИС-Мебельщик: штатная автоматическая "
                "расстановка доступна для панелей, не входящих в составные "
                "объекты (покупные изделия, блоки, полуфабрикаты). Для наших "
                "библиотечных блоков использовано чтение TFastener.Holes."
            ),
            "cnc": (
                "БАЗИС-ЧПУ читает отверстия из модели и формирует управляющие "
                "программы через GUI-экспорт; Panel.Holes и CLI-экспорт в "
                "установленной версии отсутствуют, поэтому сверловка взята из "
                "соединений, а не из выдуманного CNC-файла."
            ),
        },
        "modules": modules,
        "totals": totals,
        "limitations": [
            ("Panel.Width/Thickness кромки в API B3D не заполнены (-1/0); "
            "размеры кромки берутся из кода и проверяются отдельно."),
            ("БАЗИС-ЧПУ и технологические отчёты FastReport не автоматизированы "
            "через CLI; TFastener.Holes — штатный доступный источник координат."),
            ("L3: 8 упрощённых объектов KB/120 заменены на 16 панелей "
            "четырёх коробов H120; добавлены покупные направляющие Tandem "
            "500. Фрезеровка/сверловка под направляющие в B3D не "
            "смоделирована и требует технологического подтверждения."),
            ("U3: вторая группа из двух накладных петель добавлена из "
            "библиотечного блока; для средней створки добавлена перегородка "
            "16 мм, полка укорочена до правой секции. В PRO100 перегородка "
            "не заявлена — требуется подтверждение технолога."),
        ],
    }
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    lines = [
        "# Технологический аудит REAL-KITCHEN-02",
        "",
        "Дата: " + payload["audited_at"],
        "",
        "## Штатные механизмы БАЗИС",
        "",
        f"- Сверловка: {payload['method']['drilling']}",
        f"- Пазы: {payload['method']['grooves']}",
        f"- Кромки: {payload['method']['edges']}",
        f"- Соединения: {payload['method']['connections']}",
        f"- Автоматическая расстановка: {payload['method']['automatic_fastener_placement']}",
        f"- ЧПУ: {payload['method']['cnc']}",
        "",
        "## Итоги по модулям",
        "",
        "| Модуль | Панелей | Отверстий | Пазы | Кромок | Свес | Припуск |",
        "|---|---:|---:|---:|---:|---|---|",
    ]
    for module_id in MODULE_ORDER:
        item = modules[module_id]
        lines.append(
            f"| {module_id} | {item['panels']} | {item['holes']} | "
            f"{item['cuts']} | {item['butts']} | "
            f"{item['edge_overhang_values']} | "
            f"{item['edge_allowance_values']} |"
        )
    lines += [
        "",
        (f"Всего: панелей {totals['panels']}, отверстий {totals['holes']}, "
        f"пазов {totals['cuts']}; ненулевых свесов "
        f"{totals['edge_overhang_nonzero']}, ненулевых припусков "
        f"{totals['edge_allowance_nonzero']}."),
        "",
        "## Ограничения",
        "",
    ]
    lines += [f"- {item}" for item in payload["limitations"]]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"totals": totals}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
