"""Перенос закупочной оценки БАЗИС в каноническую смету (`Estimate`).

Зачем мост нужен
----------------
`app.services.bazis_procurement.build_procurement` уже сопоставляет строки
спецификации БАЗИС с прайсом и возвращает честную частичную закупочную
оценку: `lines` (что и по какой цене посчитано), `missing` (что не удалось
посчитать и почему), `known_purchase_cost_rub` и флаги `complete=False`,
`can_issue_kp=False`. Но эта оценка живёт отдельным словарём и не видна
единому финансовому ядру (`app.domain.estimate`): её нельзя ни показать рядом
с обычной сметой, ни запретить по ней выпуск КП штатной проверкой
`Estimate.can_approve`.

Мост ничего не считает заново: он переносит УЖЕ посчитанные закупочные строки
в `EstimateLine`, а `missing` — в блокирующие `EstimateIssue`. Цена клиенту,
работы, прибыль, зарплаты, налоги, скидка и доставка не переносятся и не
додумываются: в итогах они остаются нулями, а в `issues` явно сказано, что
цена клиенту не рассчитана.

Почему не `build_estimate`
--------------------------
`build_estimate` строит смету из `quote`-снимка и проверяет финансовые
инварианты полного расчёта: `subtotal` = себестоимость + работы и
`furniture_cash` = себестоимость + работы + прибыль + зарплаты − скидка.
У закупочной оценки работ и цены клиента нет по определению. Чтобы пройти
эти проверки, пришлось бы подставить фиктивные блоки (нулевую цену клиента
или «цена = закупка») — это и есть выдуманные деньги, а не перенос.
Поэтому смета собирается напрямую из тех же канонических dataclass'ов
(`Estimate`, `EstimateLine`, `EstimateTotals`, `EstimateIssue`) и тех же
денежных помощников (`money`, `qty`). Новых формул цены здесь нет; при
появлении полного `quote`-снимка его по-прежнему строит `build_estimate`.

Ограничения
-----------
* Это частичная закупочная оценка, а не полная себестоимость и не смета для
  клиента: `can_approve` всегда `False`, КП по ней выпускать нельзя.
* Количество строк — только то, что подтвердил прайс или геометрия БАЗИС;
  закупочное количество фурнитуры и reviewed-манифест остаются за технологом.
* `unit` и `purchase_unit` строки — единица прайса (перенос как есть):
  отдельной расчётной единицы в закупочной оценке нет.
* Количество хранится с тремя знаками (каноническое правило `qty`), сумма
  строки — закупочная `amount_rub` как есть. Если из-за округления количества
  `quantity × unit_price` расходится с суммой больше допуска, ставится
  предупреждение `procurement_line_rounding`, а не молчаливая правка.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.domain.estimate import (
    TOTAL_TOLERANCE,
    WARNING,
    Estimate,
    EstimateIssue,
    EstimateLine,
    EstimateTotals,
    qty,
)
from app.domain.money import money, to_decimal
from app.services.bazis_spec import BazisSpec

PROCUREMENT_SOURCE = "bazis_procurement"

# Категории прайса, которые встречаются в закупочных строках БАЗИС.
# Ключ — нормализованное название категории, значение — (kind, category)
# канонической сметы. Незнакомая категория не угадывается: kind пустой,
# category="other", а в issues появляется предупреждение.
_CATEGORY_KINDS: dict[str, tuple[str, str]] = {
    "лдсп": ("ldsp", "material"),
    "дсп": ("ldsp", "material"),
    "хдф": ("hdf", "material"),
    "мдф": ("hdf", "material"),
    "кромка": ("edge", "material"),
    "фасад": ("facade", "material"),
    "фасады": ("facade", "material"),
    "столешница": ("countertop", "material"),
    "столешницы": ("countertop", "material"),
    "стекло": ("glass", "material"),
    "петли": ("hinge", "hardware"),
    "петля": ("hinge", "hardware"),
    "ящики": ("drawer", "hardware"),
    "направляющие": ("drawer", "hardware"),
    "ручки": ("handle", "hardware"),
    "крепёж": ("fastener", "hardware"),
    "крепеж": ("fastener", "hardware"),
    "фурнитура": ("", "hardware"),
}


def _label(value: Any) -> str:
    """Нормализовать название категории: регистр, «ё», лишние пробелы."""
    return " ".join(str(value or "").casefold().replace("ё", "е").split())


def _kind_category(price_category: Any) -> tuple[str, str, bool]:
    """(kind, category, распознана ли категория) для строки сметы."""
    key = _label(price_category)
    kind_category = _CATEGORY_KINDS.get(key)
    if kind_category is None:
        return "", "other", False
    return kind_category[0], kind_category[1], True


def _refs_preview(row: Mapping[str, Any], limit: int = 3) -> str:
    refs = [str(ref) for ref in row.get("source_refs") or [] if ref]
    if not refs:
        return ""
    preview = ", ".join(refs[:limit])
    return preview + ("…" if len(refs) > limit else "")


def _line_reason(row: Mapping[str, Any]) -> str:
    """Провенанс строки: откуда количество и откуда цена."""
    parts = ["закупка БАЗИС"]
    source = str(row.get("source") or "").strip()
    name = str(row.get("price_name") or "").strip()
    if source and source != name:
        parts.append(f"CAD: {source}")
    basis = str(row.get("quantity_basis") or "").strip()
    if basis:
        parts.append(f"основание количества: {basis}")
    refs = _refs_preview(row)
    if refs:
        parts.append(f"источники: {refs}")
    if row.get("price_date"):
        parts.append(f"цена на {row['price_date']}")
    confirmation = str(row.get("confirmation_status") or "").strip()
    if confirmation:
        parts.append(f"подтверждение цены: {confirmation}")
    return "; ".join(parts)


def _estimate_line(row: Mapping[str, Any]) -> EstimateLine | None:
    """Перенести одну закупочную строку в каноническую строку сметы.

    Возвращает `None`, если строка неполная (нет имени, количества, цены или
    суммы). Нулевую цену вместо отсутствующей мост не подставляет: такая
    строка уходит в блокирующее замечание `procurement_line_invalid`.
    """
    name = str(row.get("price_name") or row.get("source") or "").strip()
    price_value = to_decimal(row.get("unit_price_rub"))
    amount_value = to_decimal(row.get("amount_rub"))
    quantity_value = qty(row.get("quantity"))
    if not name or price_value <= 0 or amount_value <= 0 or quantity_value <= 0:
        return None

    unit = str(row.get("unit") or "").strip()
    kind, category, _ = _kind_category(row.get("price_category"))
    return EstimateLine(
        sku=str(row.get("sku") or "").strip(),
        category=category,
        kind=kind,
        name=name,
        quantity=quantity_value,
        unit=unit,
        purchase_quantity=quantity_value,
        purchase_unit=unit,
        unit_price=money(price_value),
        total=money(amount_value),
        source=PROCUREMENT_SOURCE,
        reason=_line_reason(row),
        price_item_id=row.get("price_item_id"),
    )


def _resolve_quote_id(quote_id: str, job_id: str, spec: BazisSpec | None) -> str:
    """Идентификатор сметы: явный quote_id → job_id → номер/имя проекта БАЗИС."""
    resolved = str(quote_id or "").strip()
    if resolved:
        return resolved
    job = str(job_id or "").strip()
    if job:
        return f"bazis:{job}"
    if spec is not None:
        project = getattr(spec, "project", None)
        if isinstance(project, Mapping):
            identity = str(project.get("number") or project.get("name") or "").strip()
            if identity:
                return f"bazis:{identity}"
    return ""


def estimate_from_procurement(
    procurement: Mapping[str, Any],
    *,
    quote_id: str = "",
    job_id: str = "",
    spec: BazisSpec | None = None,
    policy_version: str = "",
    policy_status: str = "",
) -> Estimate:
    """Собрать каноническую смету из результата `build_procurement`.

    `procurement` — словарь, который вернул `build_procurement` (не
    пересчитывается). `job_id`/`quote_id`/`spec` нужны только для провенанса:
    по ним заполняется `Estimate.quote_id`. `policy_version` и `policy_status`
    не выдумываются: если политика не передана, они остаются пустыми, а смета
    получает блокирующие замечания `policy_version_missing` /
    `policy_not_approved`.

    Возвращённая смета всегда неполная: в ней есть блокирующие
    `procurement_incomplete` и `client_price_not_computed`, поэтому
    `can_approve` всегда `False` и выпуск КП по ней запрещён.
    """
    if not isinstance(procurement, Mapping):
        raise TypeError(
            "procurement должен быть словарём build_procurement, "
            f"получено {type(procurement).__name__}"
        )

    raw_lines = procurement.get("lines") or []
    raw_missing = procurement.get("missing") or []
    if not isinstance(raw_lines, (list, tuple)) or not isinstance(raw_missing, (list, tuple)):
        raise TypeError("procurement['lines'] и procurement['missing'] должны быть списками")

    lines: list[EstimateLine] = []
    issues: list[EstimateIssue] = []
    unknown_categories: list[str] = []
    unknown_seen: set[str] = set()

    for index, row in enumerate(raw_lines, start=1):
        if not isinstance(row, Mapping):
            issues.append(
                EstimateIssue(
                    code="procurement_line_invalid",
                    message=f"Строка закупки №{index} не является объектом — не перенесена",
                )
            )
            continue
        line = _estimate_line(row)
        if line is None:
            line_name = str(row.get("price_name") or row.get("source") or f"строка {index}")
            issues.append(
                EstimateIssue(
                    code="procurement_line_invalid",
                    message=(
                        f"«{line_name}»: нет положительных количества, цены или суммы — "
                        "строка не перенесена, нулевая цена не подставляется"
                    ),
                    line_name=line_name,
                )
            )
            continue
        lines.append(line)
        category = str(row.get("price_category") or "").strip()
        category_key = category.casefold()
        if not _kind_category(category)[2] and category_key not in unknown_seen:
            unknown_seen.add(category_key)
            unknown_categories.append(category or "‹категория не указана›")

        expected = money(line.quantity * line.unit_price)
        if abs(expected - line.total) > TOTAL_TOLERANCE:
            issues.append(
                EstimateIssue(
                    code="procurement_line_rounding",
                    message=(
                        f"«{line.name}»: {line.quantity} × {line.unit_price} = {expected}, "
                        f"а закупочная сумма {line.total}. Сумма строки оставлена как в "
                        "закупке; если это не округление количества — ошибка данных закупки."
                    ),
                    severity=WARNING,
                    line_name=line.name,
                )
            )

    for row in raw_missing:
        if not isinstance(row, Mapping):
            issues.append(
                EstimateIssue(
                    code="procurement_missing_invalid",
                    message="Позиция без цены в закупке не является объектом — причина потеряна",
                )
            )
            continue
        reason = str(row.get("reason") or "reason_not_provided").strip()
        source = str(row.get("source") or "").strip()
        refs = _refs_preview(row)
        details = f"; ссылки: {refs}" if refs else ""
        issues.append(
            EstimateIssue(
                code=f"procurement_missing_{reason}",
                message=(
                    f"«{source or 'позиция без названия'}»: {reason}{details}. "
                    "Строка не рассчитана: нулевая цена не подставляется, выпуск КП запрещён."
                ),
                line_name=source,
            )
        )

    line_total = money(sum((line.total for line in lines), Decimal(0)))
    known_raw = procurement.get("known_purchase_cost_rub")
    known = money(known_raw) if known_raw is not None else None
    if known is None and lines:
        issues.append(
            EstimateIssue(
                code="procurement_known_cost_missing",
                message=(
                    "В закупочной оценке есть строки, но не указана известная сумма: "
                    "итог нельзя подтвердить"
                ),
            )
        )
    elif known is not None and abs(line_total - known) > TOTAL_TOLERANCE:
        issues.append(
            EstimateIssue(
                code="procurement_lines_total_mismatch",
                message=(
                    "Сумма закупочных строк не равна known_purchase_cost_rub: "
                    f"{line_total} против {known}"
                ),
            )
        )
    purchase_cost = known if known is not None else Decimal("0.00")
    # Остальные блоки — явные нули: работы, прибыль, зарплаты, налоги, скидка и
    # доставка в закупочной оценке не рассчитаны и не подставляются.
    zero = Decimal("0.00")
    totals = EstimateTotals(
        purchase_cost=purchase_cost,
        work_cost=zero,
        profit=zero,
        salaries=zero,
        tax=zero,
        discount=zero,
        delivery_client=zero,
        furniture_cash=zero,
        final_cash=zero,
        final_noncash=zero,
    )

    if not lines:
        issues.append(
            EstimateIssue(
                code="empty_estimate",
                message="Закупочная смета БАЗИС не содержит ни одной рассчитанной строки",
            )
        )
    issues.append(
        EstimateIssue(
            code="procurement_incomplete",
            message=(
                f"Закупочная оценка БАЗИС частичная: рассчитано строк — {len(lines)}, "
                f"без цены/подтверждения — {len(raw_missing)}. "
                "Это не полная себестоимость."
            ),
        )
    )
    issues.append(
        EstimateIssue(
            code="client_price_not_computed",
            message=(
                "Цена клиенту не рассчитана: работы, прибыль, зарплаты, налоги, скидка и "
                "доставка отсутствуют (в итогах нули). Выпуск КП по закупочной оценке запрещён."
            ),
        )
    )

    if unknown_categories:
        issues.append(
            EstimateIssue(
                code="procurement_category_unknown",
                message=(
                    "Категория прайса не сопоставлена с видом сметы: "
                    + ", ".join(unknown_categories[:5])
                    + ("…" if len(unknown_categories) > 5 else "")
                    + ". Строки сохранены как «other», цена не менялась."
                ),
                severity=WARNING,
            )
        )

    policy_version = str(policy_version or "").strip()
    policy_status = str(policy_status or "").strip()
    if not policy_version:
        issues.append(
            EstimateIssue(
                code="policy_version_missing",
                message=(
                    "Версия финансовой политики не передана — в смете она пустая, "
                    "а не выдуманная"
                ),
            )
        )
    if policy_status != "approved":
        issues.append(
            EstimateIssue(
                code="policy_not_approved",
                message=(
                    "Финансовая политика не утверждена "
                    f"({policy_status or 'не передана'}) — выпуск КП запрещён"
                ),
            )
        )

    price_version = str(procurement.get("price_version") or "").strip()
    if not price_version:
        issues.append(
            EstimateIssue(
                code="price_catalog_missing",
                message=(
                    "В закупочной оценке нет версии прайса: провенанс цены неполный, "
                    "SKU и версия прайса не восстановимы"
                ),
                severity=WARNING,
            )
        )

    if spec is not None:
        spec_warnings = list(getattr(spec, "warnings", []) or [])
        if not bool(getattr(spec, "parse_complete", True)):
            preview = "; ".join(str(item) for item in spec_warnings[:3])
            issues.append(
                EstimateIssue(
                    code="spec_not_verified",
                    message=(
                        f"Экспорт БАЗИС не прошёл проверку импорта ({len(spec_warnings)} "
                        "замечаний)"
                        + (f": {preview}" if preview else "")
                        + ". Состав нельзя считать подтверждённым."
                    ),
                )
            )

    return Estimate(
        quote_id=_resolve_quote_id(quote_id, job_id, spec),
        lines=tuple(lines),
        totals=totals,
        policy_version=policy_version,
        policy_status=policy_status,
        price_catalog_version=price_version,
        issues=tuple(issues),
    )
