"""Проверка оставшихся потребностей A и финансовое влияние вариантов.

Каждый вариант — явно помеченная альтернатива, а не подтверждение технолога.
Финансовое влияние считается тем же ``calculate_order``, что и смета.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from app.services.order_calc import OrderProduct, calculate_order

SHEET_AREA = 2800 * 2070 / 1_000_000


def _impact(
    estimate: dict,
    component_deltas: Mapping[str, float],
    policy: Any,
    *,
    job_id: str = "gap-review",
) -> dict:
    from app.services.bazis_tier_estimate import TIER_BY_KEY

    base = dict(estimate.get("components") or {})
    changed = {
        key: float(base.get(key) or 0) + float(component_deltas.get(key) or 0)
        for key in ("material", "edge", "facade", "hardware", "countertop")
    }

    def final_for(values: dict) -> tuple[float, float]:
        order = calculate_order(
            [OrderProduct(
                id=job_id, name=TIER_BY_KEY["base"][0],
                material_cost=values["material"],
                edge_cost=values["edge"],
                facade_cost=values["facade"],
                hardware_cost=values["hardware"],
                countertop_cost=values["countertop"],
            )],
            trips=1,
            delivery_per_trip=policy.delivery_fee_client,
            measurement_fee=policy.measurement_fee,
            policy=policy,
        )
        return order.aggregate.final_cash, order.aggregate.final_noncash

    base_cash, base_noncash = final_for(base)
    cash, noncash = final_for(changed)
    return {
        "purchase_delta_rub": round(
            sum(float(component_deltas.get(key) or 0) for key in changed), 2
        ),
        "final_cash_delta_rub": round(cash - base_cash, 2),
        "final_noncash_delta_rub": round(noncash - base_noncash, 2),
        "component_deltas": {
            key: round(float(value), 2)
            for key, value in component_deltas.items() if value
        },
    }


def _area(registry: dict, *, role: str | None = None,
          thickness: float | None = None,
          exclude_profiles: bool = False) -> float:
    from app.services.bazis_real_kitchen_a import detail_role

    total = 0.0
    for row in registry["rows"]:
        name = str(row.get("name") or "").casefold()
        if exclude_profiles and ("профиль" in name or name.startswith("80.g")):
            continue
        row_role = detail_role(row)
        if role is not None and row_role != role:
            continue
        if thickness is not None and abs(float(row["thickness_mm"]) - thickness) > 0.01:
            continue
        total += (
            float(row["width_mm"]) * float(row["height_mm"])
            * int(float(row["quantity"])) / 1_000_000
        )
    return round(total, 4)


def build_gap_review(
    estimate: dict,
    policy: Any,
    registry: dict,
    *,
    gaps: list[dict] | None = None,
) -> dict:
    if gaps is None:
        from app.services.bazis_real_kitchen import SOURCE_HARDWARE
        from app.services.bazis_real_kitchen_a import load_source_hardware
        from app.services.bazis_real_kitchen_missing import build_missing_rows

        gaps = build_missing_rows(
            registry,
            load_source_hardware(),
            estimate,
            offer_hardware=[
                row for row in SOURCE_HARDWARE
                if str(row.get("source")) not in {"elements.txt"}
            ],
        )
    # Площадь Kronospan отдельно от уже подтверждённой LAMARTY.
    from app.services.bazis_real_kitchen_a import detail_role

    kronospan_area = round(sum(
        float(row["width_mm"]) * float(row["height_mm"])
        * int(float(row["quantity"])) / 1_000_000
        for row in registry["rows"]
        if "Kronospan" in str(row.get("material") or "")
        and detail_role(row) == "ldsp"
    ), 4)
    kronospan_sheets = max(1, math.ceil(kronospan_area * 1.3 / SHEET_AREA))
    thin_area = _area(
        registry, role=None, thickness=5, exclude_profiles=True,
    )
    # роль unclassified содержит профили и тонкие цветные детали.
    thin_area = round(sum(
        float(row["width_mm"]) * float(row["height_mm"])
        * int(float(row["quantity"])) / 1_000_000
        for row in registry["rows"]
        if detail_role(row) is None
        and abs(float(row["thickness_mm"]) - 5.0) < 0.01
        and "профиль" not in str(row.get("name") or "").casefold()
        and not str(row.get("name") or "").casefold().startswith("80.g")
    ), 4)
    other_thin_area = round(max(0.0, _area_unclassified(registry) - thin_area), 4)
    extra_area = round(sum(
        float(row["width_mm"]) * float(row["height_mm"])
        * int(float(row["quantity"])) / 1_000_000
        for row in registry.get("extra_rows") or []
    ), 4)

    rows: list[dict] = []
    for gap in gaps:
        item = str(gap.get("item") or "")
        low = item.casefold()
        options: list[dict] = []
        checked: list[str] = []
        note = ""

        def option(label: str, source: str, deltas: Mapping[str, float],
                   *, risk: str = "", status: str = "alternative",
                   options: list[dict] = options) -> None:
            impact = _impact(estimate, deltas, policy)
            options.append({
                "variant": label,
                "source": source,
                "risk": risk,
                "status": status,
                **impact,
            })

        if "firmax" in low:
            checked = [
                "price_items: FIRMAX не найдена",
                "КП 29.06: 4 ящика FIRMAX с тонкой металлической боковиной",
                "PRO100 details: 4 комплекта панелей Tandem уже в A",
                "price_items активные: ящики от 1656 ₽/шт (СТАРТ) до 4875 ₽/шт (Avantech)",
            ]
            option(
                "Оставить панели Tandem из PRO100 (не покупать готовые ящики)",
                "A уже включает 4 комплекта панелей Tandem",
                {},
                risk="нужно подтверждение, что Tandem действительно изготавливается",
                status="keep_current",
            )
            option(
                "4 готовых ящика СТАРТ h=167 × 2250 − 1 лист LAMARTY 5100",
                "price_items id 418; уменьшение листа LAMARTY",
                {"hardware": 4 * 2250.0, "material": -5100.0},
                risk="замена Tandem; размер/направляющие требуют технолога",
            )
            option(
                "4 готовых ящика Avantech You h=101 × 4875 − 1 лист LAMARTY 5100",
                "price_items id 386; уменьшение листа LAMARTY",
                {"hardware": 4 * 4875.0, "material": -5100.0},
                risk="замена Tandem; размер/направляющие требуют технолога",
            )
            note = "Двойной учёт исключён: либо панели Tandem, либо готовые ящики."
        elif "kronospan" in low:
            checked = [
                "price_items (активные/архивные): Kronospan/5500 не найдены",
                "сметы 29.06 и бюджетная книга: Kronospan 5500 не выбран",
                "КП 29.06: корпус указан LAMARTY, не Kronospan",
            ]
            option(
                f"LAMARTY текстуры {kronospan_sheets} лист. × 5600 ₽",
                "price_items id 303 + площадь/раскрой 30%",
                {"material": kronospan_sheets * 5600.0},
                risk="подмена декора/бренда; требуется технолог",
            )
            option(
                f"LAMARTY однотон {kronospan_sheets} лист. × 5100 ₽",
                "price_items id 302 + решение собственника 17.11",
                {"material": kronospan_sheets * 5100.0},
                risk="если Kronospan 5500 должен быть белым; требуется технолог",
            )
            note = (
                f"Площадь Kronospan 16 мм: {kronospan_area} м²; "
                f"оценочно {kronospan_sheets} лист. 2800×2070 с запасом 30%."
            )
        elif "тонк" in low:
            checked = [
                "price_items: Стекло (кв. м) id 108 — 2230 ₽/м²",
                "price_items: МДФ КРАШЕННЫЙ (МАТОВЫЙ) id 348 — 10400 ₽/лист",
                "смета 29.06: рифленое/бронзовое стекло 2.4 м² — близко к 5-мм деталям 2.24 м²",
            ]
            option(
                f"5-мм детали ({thin_area} м²) как стекло × 2230 ₽/м²",
                "price_items id 108 (Стекло кв. м); смета 29.06 (стекло)",
                {"hardware": thin_area * 2230.0},
                risk="назначение 5-мм деталей в PRO100 не подписано",
            )
            mdf_sheets = max(1, math.ceil(other_thin_area * 1.3 / (2800 * 1220 / 1e6)))
            option(
                f"Остальные тонкие ({other_thin_area} м²) как крашеный МДФ, {mdf_sheets} лист",
                "price_items id 348 (МДФ КРАШЕННЫЙ МАТОВЫЙ) 10400 ₽/лист",
                {"material": mdf_sheets * 10400.0},
                risk="толщины 6/8/10/14 мм и формат листа не подтверждены",
            )
            note = (
                f"5-мм площадь {thin_area} м², остальные тонкие {other_thin_area} м²; "
                "требуется технолог."
            )
        elif "профил" in low:
            checked = [
                "price_items активные: GOLA id 476 1835, 477 1860, 478 3550, 479 769 ₽/шт",
                "смета 29.06, строка 299: GOLA горизонтальный 3 м — 2 шт × 3550",
                "PRO100 details: 80.G13 и GOLA Scilm — 5 строк / 8 шт",
            ]
            option(
                "2 хлыста GOLA горизонтальный 3 м × 3550 ₽",
                "price_items id 478; смета 29.06 строка 299 (2 шт)",
                {"hardware": 2 * 3550.0},
                risk="марка/сечение 80.G13 и Scilm не подтверждены",
            )
            option(
                "GOLA G-образный верхний 8 шт × 769 ₽",
                "price_items id 479 (3 м, верхние базы)",
                {"hardware": 8 * 769.0},
                risk="8 шт соответствуют 8 деталям, но длина/назначение не подтверждены",
            )
            note = "Профили требуют сопоставления артикула/сечения технологом."
        elif "кромк" in low:
            checked = [
                "price_items: EXTRAVERT 0,4×19 18 ₽/м, 0,8×19 32 ₽/м, EVO 1×22 45 ₽/м",
                "смета 29.06: EXTRAVERT 100/100 м, EVO 70 м",
                "геометрический расчёт A: 190.58 м",
            ]
            edge_amount = float(
                (estimate.get("financial_by_spec_basis") or {})
                .get("purchase_by_basis", {})
                .get("alternative_edge_rule", 0)
            )
            option(
                "Принять геометрическое правило кромки",
                "альтернативная строка A (кромка), смета 29.06",
                {"edge": edge_amount},
                risk="стороны оклейки/марка кромки требуют подписи технолога",
                status="alternative_rule",
            )
            note = "Цены кромки уже существуют; отсутствует подтверждение правила."
        elif "клипс" in low:
            checked = [
                "price_items: клипса на цоколь не найдена",
                "смета 29.06, строка 302: комплект уголков для цоколя 250 ₽",
            ]
            option(
                "Комплект уголков/клипс для цоколя 1 набор × 250 ₽",
                "смета 29.06, строка 302 (историческая цена)",
                {"hardware": 250.0},
                risk="иная позиция/комплектность; требуется подтверждение",
                status="historical_alternative",
            )
            note = "В текущем прайсе позиции нет."
        elif "розет" in low:
            checked = [
                "price_items: розетка не найдена",
                "сметы/КП: цена розетки не выделена",
            ]
            option(
                "Исключить из закупки мебели — поставляет заказчик/электрик",
                "проектное решение по умолчанию",
                {},
                risk="потребуется отдельная строка работ/оборудования",
                status="exclude",
            )
            note = "Нет локальной цены; вариант — исключить из мебельной закупки."
        elif (
            "саморез" in low or "мoрeз" in low or "мopез" in low
            or "3.5" in low or "3,5" in low or "4х16" in low or "4x16" in low
        ):
            checked = [
                "price_items: саморез 3,5×15 и 4×16 не найдены",
                "price_items: Конфирмат 7×50 id 523 — 2 ₽/шт (не тот крепёж)",
                "старый аудит: саморез 4×16 оценивался 2 ₽/шт",
            ]
            qty = 24 if "3.5" in low or "3,5" in low else 64
            option(
                f"Прокси-цена 2 ₽/шт × {qty}",
                "price_items id 523 / старый аудит; позиция не подтверждена",
                {"hardware": qty * 2.0},
                risk="тип/размер самореза не подтверждён",
                status="historical_alternative",
            )
            note = "Точной позиции в текущем прайсе нет."
        elif "стоев" in low:
            checked = [
                "PRO100 details: 8 строк / 10 единиц вне реестра 168",
                "price_items: Kronospan 5500 отсутствует; LAMARTY текстуры 5600, однотон 5100",
            ]
            sheets = max(1, math.ceil(extra_area * 1.3 / SHEET_AREA))
            option(
                f"Включить как LAMARTY текстуры {sheets} лист × 5600",
                "price_items id 303; площадь 2.47 м²",
                {"material": sheets * 5600.0},
                risk="подтверждение состава технологом",
            )
            option(
                f"Включить как LAMARTY однотон {sheets} лист × 5100",
                "price_items id 302; площадь 2.47 м²",
                {"material": sheets * 5100.0},
                risk="подтверждение состава технологом",
            )
            note = "Строки вне утверждённого реестра 168; решение технолога."
        else:
            checked = ["локальные прайсы и проектные документы проверены"]
            note = "Вариант требует решения технолога/менеджера."

        rows.append({
            "item": item,
            "original_missing": gap,
            "checked_sources": checked,
            "options": options,
            "recommended": options[0]["variant"] if options else None,
            "note": note,
            "purchase_impact_min_rub": min(
                (option["purchase_delta_rub"] for option in options),
                default=None,
            ),
            "purchase_impact_max_rub": max(
                (option["purchase_delta_rub"] for option in options),
                default=None,
            ),
            "final_cash_impact_min_rub": min(
                (option["final_cash_delta_rub"] for option in options),
                default=None,
            ),
            "final_cash_impact_max_rub": max(
                (option["final_cash_delta_rub"] for option in options),
                default=None,
            ),
        })
    # Максимальный диагностический сценарий: к A (включая альтернативные
    # замены и кромку) добавляем по первому локальному варианту каждую
    # оставшуюся потребность; розетка исключается, ящики остаются Tandem.
    upper_deltas: dict[str, float] = {}
    upper_choices: list[dict] = []
    for row in rows:
        low = row["item"].casefold()
        if "кромк" in low or "розет" in low or "firmax" in low:
            continue
        if not row["options"]:
            continue
        if "тонк" in low:
            # 5-мм стекло и остальные тонкие — разные подкатегории.
            chosen_rows = row["options"]
        else:
            chosen_rows = [row["options"][0]]
        for chosen in chosen_rows:
            upper_choices.append({
                "item": row["item"], "variant": chosen["variant"],
                "purchase_delta_rub": chosen["purchase_delta_rub"],
            })
            for key, value in (chosen.get("component_deltas") or {}).items():
                upper_deltas[key] = upper_deltas.get(key, 0.0) + float(value)
    upper_impact = _impact(estimate, upper_deltas, policy)
    return {
        "project": "REAL-KITCHEN-02",
        "contour": "A",
        "basis": "original_and_alternatives",
        "rows": rows,
        "summary": {
            "gaps": len(rows),
            "with_local_options": sum(1 for row in rows if row["options"]),
            "without_local_price": sum(1 for row in rows if not row["options"]),
            "note": (
                "Все варианты — альтернативы; они не являются подтверждением "
                "технолога. Финансовое влияние рассчитано calculate_order."
            ),
        },
        "upper_bound_scenario": {
            "basis": "A_max_plus_local_alternatives",
            "note": (
                "Верхняя диагностическая оценка: включает альтернативные "
                "материалы/фурнитуру A и по первому локальному варианту "
                "каждой оставшейся категории. Не является подтверждённой "
                "закупкой и не разрешает цену клиенту."
            ),
            "choices": upper_choices,
            **upper_impact,
        },
    }


def _area_unclassified(registry: dict) -> float:
    from app.services.bazis_real_kitchen_a import detail_role

    total = 0.0
    for row in registry["rows"]:
        if detail_role(row) is not None:
            continue
        name = str(row.get("name") or "").casefold()
        if "профиль" in name or name.startswith("80.g"):
            continue
        total += (
            float(row["width_mm"]) * float(row["height_mm"])
            * int(float(row["quantity"])) / 1_000_000
        )
    return round(total, 4)


__all__ = ["build_gap_review"]
