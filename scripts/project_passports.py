"""Этап A: паспорт каждого проекта и карантин физически несогласованных данных."""

from __future__ import annotations

import json
from pathlib import Path


def _load(name: str) -> dict:
    path = Path("temp") / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def build_passport(record: dict, supplement: dict | None, project_id: str = "P00") -> dict:
    estimate = record.get("estimate") or {}
    components = estimate.get("components") or {}
    manager = record.get("manager") or {}
    quantities = manager.get("quantities") or {}
    coverage = (supplement or {}).get("coverage")
    ldsp_ratio = (supplement or {}).get("ldsp_ratio")
    derived_sheets = float(components.get("ldsp_sheets") or 0)
    manager_sheets = float(quantities.get("ldsp") or 0)
    quarantine: list[str] = []
    review: list[str] = []
    if coverage is not None and not 0.7 <= float(coverage) <= 1.3:
        # Это может быть ошибкой реконструкции, а не дефектом данных:
        # в карантин не отправляем, только помечаем на разбор.
        review.append("покрытие стоимости вне 0.7–1.3 — разобрать причину")
    if ldsp_ratio is not None and float(ldsp_ratio) < 0.7:
        quarantine.append(
            f"LDSP менеджера {manager_sheets:g} листов против {derived_sheets:g} расчётных"
        )
    project = str(record.get("project") or "")
    sheet = str(record.get("sheet") or "")
    text = f"{project} {sheet}".casefold()
    category = "не указана"
    for word, value in (
        ("кухн", "кухня"),
        ("шкаф", "шкаф"),
        ("гардероб", "гардероб"),
        ("ванн", "ванная"),
        ("кабинет", "кабинет"),
        ("прихож", "прихожая"),
    ):
        if word in text:
            category = value
            break
    return {
        "id": project_id,
        "category": category,
        "source_format": "manager_xlsx + pro100_details",
        "source": {
            "confidence": record.get("confidence"),
        },
        "dimensions": None,
        "modules": None,
        "facades": None,
        "drawers": quantities.get("drawers"),
        "details": {
            "ldsp_sheets": derived_sheets,
            "hdf_sheets": components.get("hdf_sheets"),
            "edge_m": components.get("edge_m"),
        },
        "materials": None,
        "grain": None,
        "manager_quantities": quantities,
        "manager_cost": manager.get("cost"),
        "derived_cost": estimate.get("derived_cost"),
        "error": record.get("error"),
        "provenance": {
            "manager": "xlsx расчёт менеджера",
            "derived": "реконструкция из деталировки ПРО100",
            "cost": "базовый прайс",
        },
        "completeness": {
            "has_manager_cost": manager.get("cost") is not None,
            "has_manager_quantities": bool(quantities),
            "has_derived_spec": bool(components),
            "dimensions_confirmed": False,
            "modules_confirmed": False,
        },
        "quarantine": quarantine,
        "quarantine_reason": "; ".join(quarantine) or None,
        "review_reasons": review,
        "split": "quarantine" if quarantine else "calibration",
        "split_note": (
            "независимый контрольный набор пока отсутствует; "
            "все валидные проекты уже использовались для калибровки"
        ),
    }


def main() -> int:
    cost = _load("reconstruction_cost.json")
    supplement = _load("reconstruction_supplement.json")
    sup_rows = {
        (row.get("project"), row.get("sheet")): row
        for row in supplement.get("completed") or []
    }
    records = list(cost.get("accepted") or []) + list(cost.get("rejected") or [])
    passports = []
    project_map = {}
    for index, record in enumerate(records, start=1):
        project_id = f"P{index:02d}"
        project_map[project_id] = str(record.get("project") or "")
        passports.append(
            build_passport(
                record,
                sup_rows.get((record.get("project"), record.get("sheet"))),
                project_id,
            )
        )
    Path("temp").mkdir(exist_ok=True)
    Path("temp/passports_project_map.json").write_text(
        json.dumps(project_map, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    payload = {
        "version": "2026-12-13",
        "count": len(passports),
        "quarantine": sum(1 for item in passports if item["quarantine"]),
        "calibration": sum(1 for item in passports if item["split"] == "calibration"),
        "independent": 0,
        "note": "Неисключённые проекты остаются в выборке; карантин показан отдельно.",
        "projects": passports,
    }
    Path("docs/project_passports_2026-12-13.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Паспорта проектов — 2026-12-13",
        "",
        f"Всего: **{len(passports)}**, в карантине: **{payload['quarantine']}**, "
        f"калибровочных: **{payload['calibration']}**, независимых: **0**.",
        "",
        "Независимый контрольный набор пока не сформирован: все валидные "
        "проекты уже участвовали в калибровке. Это ограничение, а не приёмка.",
        "",
        "| Проект | Категория | Ошибка | Карантин |",
        "|---|---|---|---|",
    ]
    for item in passports:
        error = item.get("error")
        lines.append(
            f"| {item['id']} | {item['category']} | "
            f"{error * 100:.1f} % | {item['quarantine_reason'] or '—'} |"
            if error is not None
            else f"| {item['id']} | {item['category']} | — | "
            f"{item['quarantine_reason'] or '—'} |"
        )
    Path("docs/project_passports_2026-12-13.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(json.dumps({k: payload[k] for k in ("count", "quarantine")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
