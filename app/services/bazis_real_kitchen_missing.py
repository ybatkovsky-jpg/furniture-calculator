"""Короткий перечень недостающих цен и технических характеристик.

Перечень строится только по фактическим missing контура A и реестру 168
деталей. Никакие исторические цены в него не подставляются.
"""

from __future__ import annotations

from collections import defaultdict

from app.services.bazis_real_kitchen_a import detail_role


def build_missing_rows(
    registry: dict,
    hardware: list[dict],
    estimate: dict,
    *,
    offer_hardware: list[dict] | None = None,
) -> list[dict]:
    missing = estimate.get("missing") or []
    lines = (estimate.get("procurement") or {}).get("lines") or []
    priced = {str(line.get("source") or "") for line in lines}
    priced_design: set[tuple[str, str]] = set()
    for assignment in estimate.get("assignments") or []:
        if not assignment.get("price_item_id"):
            continue
        role = str(assignment.get("role") or "")
        design = str(
            assignment.get("design_material") or assignment.get("source") or ""
        )
        if role and design:
            priced_design.add((role, design))
    reasons_by_source: dict[str, set[str]] = defaultdict(set)
    for item in missing:
        reasons_by_source[str(item.get("source") or "")].add(
            str(item.get("reason") or "")
        )

    rows: list[dict] = []

    # Материалы, у которых нет подтверждённой цены/характеристик.
    material_usage: dict[tuple[str, str, str], dict] = {}
    for row in registry["rows"]:
        material = str(row["material"])
        role = detail_role(row) or "unclassified"
        thickness = f"{float(row['thickness_mm']):g}"
        key = (material, role, thickness)
        bucket = material_usage.setdefault(key, {
            "material": material, "role": role, "thickness_mm": thickness,
            "rows": 0, "units": 0,
            "example": str(row.get("name") or row.get("row_id")),
            "row_ids": [],
        })
        bucket["rows"] += 1
        bucket["units"] += int(float(row["quantity"]))
        bucket["row_ids"].append(row["row_id"])

    thin_units = 0
    thin_rows = 0
    thin_thicknesses: set[str] = set()
    profile_units = 0
    profile_rows = 0
    for (material, role, thickness), bucket in sorted(material_usage.items()):
        if material in priced or (role, material) in priced_design:
            continue
        folded = bucket["example"].casefold()
        if role == "unclassified" and (
            "профиль" in folded or folded.startswith("80.g")
        ):
            profile_units += bucket["units"]
            profile_rows += bucket["rows"]
            continue
        if role == "unclassified":
            thin_units += bucket["units"]
            thin_rows += bucket["rows"]
            thin_thicknesses.add(thickness)
            continue
        reasons = reasons_by_source.get(material, set())
        kind = (
            "цена + характеристики"
            if reasons & {"no_compatible_tier_material", "material_incompatible"}
            else "цена/артикул"
        )
        rows.append({
            "item": material,
            "kind": kind,
            "quantity": f"{bucket['units']} шт ({bucket['rows']} строк)",
            "thickness_mm": thickness,
            "used_in": f"роль {role}",
            "who": "менеджер + технолог",
            "missing": (
                "подтвердить артикул, толщину, формат листа и цену; "
                "без подтверждения подмена материала запрещена"
            ),
            "row_ids": bucket["row_ids"],
        })
    if thin_units:
        rows.append({
            "item": "Тонкие цветные детали (Цвета\\Белый, Цвета\\Чёрный и др.)",
            "kind": "характеристики + цена",
            "quantity": f"{thin_units} шт ({thin_rows} строк)",
            "thickness_mm": ", ".join(sorted(thin_thicknesses, key=float)),
            "used_in": "вне 90 панелей реконструкции",
            "who": "технолог + менеджер",
            "missing": (
                "назначение и материал (профиль/фасад/вставка/стекло), "
                "толщина и единица измерения, затем цена"
            ),
            "row_ids": [],
        })
    if profile_units:
        rows.append({
            "item": "Профили GOLA / 80.G13.AL707",
            "kind": "характеристики + цена",
            "quantity": f"{profile_units} шт ({profile_rows} строк)",
            "thickness_mm": "—",
            "used_in": "профиль, не листовая панель",
            "who": "технолог + менеджер",
            "missing": "подтвердить артикул профиля и единицу (шт/м), затем цену",
            "row_ids": [],
        })

    # Кромка отсутствует в PRO100 details.txt; если она рассчитана
    # геометрическим правилом, технолог всё равно должен подтвердить правило.
    edge_lines = [line for line in lines if line.get("role") == "edge"]
    has_edge_assignment = any(
        str(item.get("kind") or "") == "edge"
        for item in estimate.get("assignments") or []
    )
    if (
        any("edge_list_unverified" in reasons for reasons in reasons_by_source.values())
        or edge_lines or has_edge_assignment
        or any(
            detail_role(row) in ("ldsp", "facades")
            for row in registry["rows"]
        )
    ):
        edge_meters = sum(float(line.get("quantity") or 0) for line in edge_lines)
        rows.append({
            "item": "Кромка к деталям PRO100",
            "kind": "техническая характеристика (подтверждение правила)",
            "quantity": (
                f"{edge_meters:.2f} м (расчёт по геометрии)"
                if edge_meters else "не выгружено из PRO100"
            ),
            "thickness_mm": "—",
            "used_in": "все 168 деталей реестра",
            "who": "технолог",
            "missing": (
                "подтвердить правило оклейки: 0,8 мм по передней кромке + "
                "0,4 мм по двум торцам корпуса, 1×22 мм по периметру фасада; "
                "цены кромки взяты из прайса/сметы 29.06"
            ),
            "row_ids": [],
        })

    for item in hardware:
        name = str(item.get("name") or "")
        if name in priced:
            continue
        if not reasons_by_source.get(name):
            continue
        rows.append({
            "item": name,
            "kind": "цена + артикул",
            "quantity": f"{float(item.get('quantity') or 0):g} {item.get('unit') or 'шт'}",
            "thickness_mm": "—",
            "used_in": "PRO100 elements.txt",
            "who": "менеджер",
            "missing": "подтвердить артикул и цену за единицу",
            "row_ids": [],
        })

    for item in offer_hardware or []:
        rows.append({
            "item": str(item.get("name") or ""),
            "kind": "подтверждение состава + цена",
            "quantity": f"{float(item.get('quantity') or 0):g} {item.get('unit') or 'шт'}",
            "thickness_mm": "—",
            "used_in": "КП 29.06, отсутствует в PRO100 elements.txt",
            "who": "технолог + менеджер",
            "missing": (
                "подтвердить, входит ли позиция в заказ, и указать "
                "артикул/характеристики/цену"
            ),
            "row_ids": [],
        })

    extra_rows = registry.get("extra_rows") or []
    if extra_rows:
        rows.append({
            "item": "Стоевая (8 строк PRO100 details.txt)",
            "kind": "подтверждение состава",
            "quantity": (
                f"{sum(int(float(row['quantity'])) for row in extra_rows)} шт "
                f"({len(extra_rows)} строк)"
            ),
            "thickness_mm": "16",
            "used_in": "вне утверждённого реестра 168 деталей",
            "who": "технолог + менеджер",
            "missing": (
                "подтвердить, включать ли эти детали в заказ, и дать "
                "цену/артикул материала"
            ),
            "row_ids": [str(row.get("row_id")) for row in extra_rows],
        })
    return rows


def render_markdown(rows: list[dict], *, registry: dict) -> str:
    lines = [
        "# REAL-KITCHEN-02: что заполнить менеджеру и технологу",
        "",
        (
            "Контур A: точная деталировка PRO100 (168 деталей). "
            "Историческая стоимость не использовалась. "
            "Пустые поля таблицы заполняет менеджер/технолог."
        ),
        "",
        (
            f"Реестр: **{registry.get('totals', {}).get('units')} деталей / "
            f"{registry.get('totals', {}).get('rows')} строк**. "
            "Позиции без подтверждённой цены не заменяются аналогами."
        ),
        "",
        "| № | Что заполнить | Что отсутствует | Кол-во | Толщина, мм | Где используется | Кто | Цена/ед. | Артикул | Подтверждение |",
        "|---:|---|---|---|---|---|---|---|---|---|",
    ]
    for index, row in enumerate(rows, 1):
        lines.append(
            f"| {index} | {row['item']} | {row['missing']} | "
            f"{row['quantity']} | {row['thickness_mm']} | {row['used_in']} | "
            f"{row['who']} |  |  |  |"
        )
    lines += [
        "",
        (
            "Примечание: цены и характеристики вносятся в прайс/подтверждение "
            "отдельным согласованным действием; рабочая БД и финансовая "
            "политика этим отчётом не изменяются."
        ),
        "",
    ]
    return "\n".join(lines)


__all__ = ["build_missing_rows", "render_markdown"]
