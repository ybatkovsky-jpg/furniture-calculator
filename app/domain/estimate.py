"""Канонический неизменяемый сметный расчёт (production readiness, P0).

Зачем модуль нужен
------------------
До него «снимок» `quote` был словарём: строки хранились как `float`, у позиции
не было ни SKU, ни закупочной/расчётной единицы, а итог проверялся только
косвенно. Из-за этого нельзя было доказать, что сумма строк равна итогу, что
цена взята из зафиксированного прайса и что КП выпущено по той же версии
сметы, которую утвердил менеджер.

`Estimate` — единственная каноническая форма priced estimate:

* все деньги и количества — `Decimal`, округление `ROUND_HALF_UP` до копейки;
* каждая строка имеет SKU (или явную причину, почему его нет), категорию,
  расчётную и закупочную единицы, количество, цену, сумму, источник и причину;
* итоги разложены на закупку, работы, прибыль, налоги, скидку и доставку —
  без смешивания;
* проверки (`issues`) блокируют утверждение, если строка без цены, есть дубль,
  сумма строк не сходится с итогом или политика не утверждена.

Модуль не меняет расчётный движок: он строит каноническое представление из
готового `quote`-снимка. Это важно, чтобы чат, веб, Excel и КП видели один и
тот же набор строк и одну и ту же версию.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.domain.money import money, to_decimal

ESTIMATE_SCHEMA_VERSION = "1.0"
CURRENCY = "RUB"

# Допуск сверки строк с итогом: копейки, а не рубли. Строки округляются по
# отдельности, поэтому расхождение в 1 копейку — норма, больше — ошибка данных.
TOTAL_TOLERANCE = Decimal("0.05")
_QUANTITY = Decimal("0.001")

BLOCKING = "blocking"
WARNING = "warning"


def qty(value: Any) -> Decimal:
    """Количество: 3 знака, HALF_UP (деньги округлять до копеек нельзя)."""
    return to_decimal(value).quantize(_QUANTITY, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PriceRef:
    """Позиция прайса, из которой взята цена (снимок, а не живая БД)."""

    item_id: int | None
    sku: str
    name: str
    category: str
    unit: str
    unit_price: Decimal

    def as_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "sku": self.sku,
            "name": self.name,
            "category": self.category,
            "unit": self.unit,
            "unit_price": str(money(self.unit_price)),
        }


@dataclass(frozen=True)
class PriceCatalog:
    """Неизменяемый снимок прайса для расшифровки строк сметы.

    Хранит только то, что нужно для аудита сметы. Живая БД не читается: если
    прайс обновился, сохранённая смета не должна измениться.
    """

    refs: tuple[PriceRef, ...] = ()
    version: str = ""

    @classmethod
    def from_items(cls, items: Iterable[Any], *, version: str = "") -> PriceCatalog:
        """Собрать снимок из объектов PriceItem (или совместимых)."""
        refs: list[PriceRef] = []
        for item in items:
            price = getattr(item, "unit_price", None)
            if price is None:
                continue
            try:
                price_value = to_decimal(price)
            except (TypeError, ValueError):
                continue
            if price_value <= 0:
                continue
            refs.append(
                PriceRef(
                    item_id=getattr(item, "id", None),
                    sku=str(getattr(item, "sku", "") or ""),
                    name=str(getattr(item, "name", "") or ""),
                    category=str(getattr(item, "category", "") or ""),
                    unit=str(getattr(item, "price_unit", "") or ""),
                    unit_price=price_value,
                )
            )
        refs.sort(key=lambda ref: (ref.item_id or 0, ref.name, ref.unit))
        catalog = cls(refs=tuple(refs), version=version)
        return catalog if version else cls(refs=tuple(refs), version=catalog.compute_version())

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> PriceCatalog:
        data = data or {}
        refs = tuple(
            PriceRef(
                item_id=row.get("item_id"),
                sku=str(row.get("sku") or ""),
                name=str(row.get("name") or ""),
                category=str(row.get("category") or ""),
                unit=str(row.get("unit") or ""),
                unit_price=money(row.get("unit_price")),
            )
            for row in data.get("refs") or []
        )
        return cls(refs=refs, version=str(data.get("version") or ""))

    def compute_version(self) -> str:
        """Стабильный хэш содержимого прайса (для аудита «какой прайс»)."""
        payload = json.dumps(
            [ref.as_dict() for ref in self.refs],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def find(self, name: str, unit: str = "") -> PriceRef | None:
        """Точное совпадение по названию (и единице, если она задана).

        Никакого нечёткого поиска: SKU для обязательной позиции нельзя
        «угадать». Нет точного совпадения — SKU остаётся пустым, а причина
        попадает в строку.
        """
        target = (name or "").strip().casefold()
        if not target:
            return None
        for ref in self.refs:
            if ref.name.strip().casefold() != target:
                continue
            if unit and ref.unit and ref.unit != unit:
                continue
            return ref
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "refs": [ref.as_dict() for ref in self.refs],
        }


@dataclass(frozen=True)
class EstimateIssue:
    """Замечание к смете. blocking — утверждение запрещено."""

    code: str
    message: str
    severity: str = BLOCKING
    line_name: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
            "line_name": self.line_name,
        }


@dataclass(frozen=True)
class EstimateLine:
    """Строка канонической сметы."""

    sku: str
    category: str
    kind: str
    name: str
    quantity: Decimal
    unit: str
    purchase_quantity: Decimal
    purchase_unit: str
    unit_price: Decimal
    total: Decimal
    source: str
    reason: str
    module_id: int | None = None
    door_index: int | None = None
    field: str | None = None
    price_item_id: int | None = None

    @property
    def is_priced(self) -> bool:
        """Строка имеет цену. «included» с причиной — тоже цена (0 допустим)."""
        if self.source == "included":
            return bool(self.reason)
        return self.unit_price > 0 and self.source != "missing"

    def as_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "category": self.category,
            "kind": self.kind,
            "name": self.name,
            "quantity": str(self.quantity),
            "unit": self.unit,
            "purchase_quantity": str(self.purchase_quantity),
            "purchase_unit": self.purchase_unit,
            "unit_price": str(self.unit_price),
            "total": str(self.total),
            "source": self.source,
            "reason": self.reason,
            "module_id": self.module_id,
            "door_index": self.door_index,
            "field": self.field,
            "price_item_id": self.price_item_id,
        }


@dataclass(frozen=True)
class EstimateTotals:
    """Итоги сметы: каждый блок отдельно, без смешивания."""

    purchase_cost: Decimal = Decimal(0)      # материалы и фурнитура
    work_cost: Decimal = Decimal(0)          # изготовление, монтаж, проект, накладные
    profit: Decimal = Decimal(0)
    salaries: Decimal = Decimal(0)           # техдир, менеджер, дизайнер
    tax: Decimal = Decimal(0)                # УСН (управленческий результат)
    discount: Decimal = Decimal(0)           # отрицательная = наценка
    delivery_client: Decimal = Decimal(0)
    furniture_cash: Decimal = Decimal(0)
    final_cash: Decimal = Decimal(0)
    final_noncash: Decimal = Decimal(0)

    @classmethod
    def from_quote_totals(cls, totals: Mapping[str, Any] | None) -> EstimateTotals:
        totals = totals or {}

        def value(name: str) -> Decimal:
            return money(totals.get(name) or 0)

        return cls(
            purchase_cost=value("cost_price"),
            work_cost=money(
                to_decimal(totals.get("manufacturing") or 0)
                + to_decimal(totals.get("installation") or 0)
                + to_decimal(totals.get("measurement") or 0)
                + to_decimal(totals.get("design") or 0)
                + to_decimal(totals.get("overhead") or 0)
                + to_decimal(totals.get("risk_reserve") or 0)
            ),
            profit=value("profit"),
            salaries=money(
                to_decimal(totals.get("tech_director") or 0)
                + to_decimal(totals.get("manager_salary") or 0)
                + to_decimal(totals.get("designer_salary") or 0)
            ),
            tax=value("tax_accrual"),
            discount=value("discount_amount"),
            delivery_client=value("delivery_client"),
            furniture_cash=value("furniture_cash"),
            final_cash=value("final_cash"),
            final_noncash=value("final_noncash"),
        )

    def as_dict(self) -> dict[str, str]:
        return {name: str(getattr(self, name)) for name in self.__dataclass_fields__}


@dataclass(frozen=True)
class Estimate:
    """Каноническая смета: строки + итоги + провенанс."""

    quote_id: str
    lines: tuple[EstimateLine, ...]
    totals: EstimateTotals
    policy_version: str
    policy_status: str
    price_catalog_version: str
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds")
    )
    schema_version: str = ESTIMATE_SCHEMA_VERSION
    currency: str = CURRENCY
    issues: tuple[EstimateIssue, ...] = ()

    @property
    def blocking_issues(self) -> tuple[EstimateIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == BLOCKING)

    @property
    def can_approve(self) -> bool:
        return not self.blocking_issues and bool(self.lines)

    @property
    def line_total(self) -> Decimal:
        return money(sum((line.total for line in self.lines), Decimal(0)))

    def content_hash(self) -> str:
        """Хэш содержимого: по нему проверяется, что КП собрано из версии."""
        payload = json.dumps(
            {
                "lines": [line.as_dict() for line in self.lines],
                "totals": self.totals.as_dict(),
                "policy_version": self.policy_version,
                "price_catalog_version": self.price_catalog_version,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "currency": self.currency,
            "quote_id": self.quote_id,
            "created_at": self.created_at,
            "policy_version": self.policy_version,
            "policy_status": self.policy_status,
            "price_catalog_version": self.price_catalog_version,
            "lines": [line.as_dict() for line in self.lines],
            "totals": self.totals.as_dict(),
            "issues": [issue.as_dict() for issue in self.issues],
            "can_approve": self.can_approve,
            "content_hash": self.content_hash(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> Estimate:
        data = data or {}
        lines = tuple(
            EstimateLine(
                sku=str(row.get("sku") or ""),
                category=str(row.get("category") or ""),
                kind=str(row.get("kind") or ""),
                name=str(row.get("name") or ""),
                quantity=qty(row.get("quantity")),
                unit=str(row.get("unit") or ""),
                purchase_quantity=qty(row.get("purchase_quantity")),
                purchase_unit=str(row.get("purchase_unit") or ""),
                unit_price=money(row.get("unit_price")),
                total=money(row.get("total")),
                source=str(row.get("source") or ""),
                reason=str(row.get("reason") or ""),
                module_id=row.get("module_id"),
                door_index=row.get("door_index"),
                field=row.get("field"),
                price_item_id=row.get("price_item_id"),
            )
            for row in data.get("lines") or []
        )
        totals_data = data.get("totals") or {}
        totals = EstimateTotals(
            **{
                name: money(totals_data.get(name))
                for name in EstimateTotals.__dataclass_fields__
            }
        )
        return cls(
            quote_id=str(data.get("quote_id") or ""),
            lines=lines,
            totals=totals,
            policy_version=str(data.get("policy_version") or ""),
            policy_status=str(data.get("policy_status") or ""),
            price_catalog_version=str(data.get("price_catalog_version") or ""),
            created_at=str(data.get("created_at") or ""),
            schema_version=str(data.get("schema_version") or ESTIMATE_SCHEMA_VERSION),
            currency=str(data.get("currency") or CURRENCY),
            issues=tuple(
                EstimateIssue(
                    code=str(row.get("code") or ""),
                    message=str(row.get("message") or ""),
                    severity=str(row.get("severity") or BLOCKING),
                    line_name=str(row.get("line_name") or ""),
                )
                for row in data.get("issues") or []
            ),
        )


def _line_category(row: Mapping[str, Any]) -> str:
    category = str(row.get("cost_type") or "")
    if category:
        return category
    kind = str(row.get("kind") or "")
    if kind in {"ldsp", "edge", "hdf", "facade", "countertop", "glass"}:
        return "material"
    if kind in {
        "hinge", "drawer", "drawer_internal", "handle", "gola", "push_open",
        "lift", "fastener", "rod", "bottle_holder", "cutlery_tray",
        "drying_rack", "hygienic_mat", "led",
    }:
        return "hardware"
    return "other"


def _line_reason(row: Mapping[str, Any], price_ref: PriceRef | None) -> str:
    note = str(row.get("note") or row.get("reason") or "").strip()
    source = str(row.get("price_source") or row.get("source") or "")
    if source == "missing":
        return note or "цена не задана"
    if source == "included":
        return note or "включено в стоимость, отдельная цена не начисляется"
    if price_ref is not None:
        return note or f"прайс: {price_ref.name} (позиция {price_ref.item_id})"
    return note or "цена из выбранной позиции (SKU не задан в прайсе)"


def build_estimate(
    quote: Mapping[str, Any],
    *,
    quote_id: str = "",
    catalog: PriceCatalog | None = None,
    legacy_catalog: bool = True,
) -> Estimate:
    """Построить каноническую смету из `quote`-снимка.

    `legacy_catalog=True` разрешает пустой каталог: старые снимки не содержат
    SKU, и блокировать их задним числом нельзя. Но отсутствие истории прайса
    отмечается предупреждением, а не молчанием.
    """
    stored_catalog = quote.get("price_catalog")
    if stored_catalog:
        # Всегда снимок из quote: смета не должна зависеть от живой БД.
        catalog = PriceCatalog.from_dict(stored_catalog)
    elif catalog is None:
        catalog = PriceCatalog()
    issues: list[EstimateIssue] = []
    rows = list(quote.get("lines") or [])
    lines: list[EstimateLine] = []
    sku_missing_names: list[str] = []

    for index, row in enumerate(rows, start=1):
        name = str(row.get("name") or f"строка {index}")
        quantity = qty(row.get("quantity"))
        unit_price = money(row.get("unit_price"))
        total = money(row.get("amount") if row.get("amount") is not None else row.get("total"))
        unit = str(row.get("unit") or "")
        source = str(row.get("price_source") or row.get("source") or "")

        price_ref = catalog.find(name, unit)
        sku = str(row.get("sku") or (price_ref.sku if price_ref else "") or "")
        if not sku:
            sku_missing_names.append(name)

        expected = money(quantity * unit_price)
        if quantity <= 0:
            issues.append(
                EstimateIssue(
                    code="zero_quantity",
                    message=f"«{name}»: нулевое количество при ненулевой строке",
                    line_name=name,
                )
            )
        if source == "missing" or unit_price <= 0 and source != "included":
            issues.append(
                EstimateIssue(
                    code="price_missing",
                    message=f"«{name}»: цена не задана — выпуск КП запрещён",
                    line_name=name,
                )
            )
        elif abs(expected - total) > TOTAL_TOLERANCE:
            # У строки «включено» (стекло) цена за единицу выводится обратным
            # делением из суммы, поэтому расхождение округления допустимо —
            # но оно должно быть видно, а не растворяться.
            mismatch_severity = WARNING if source == "included" else BLOCKING
            issues.append(
                EstimateIssue(
                    code="line_total_mismatch",
                    message=(
                        f"«{name}»: {quantity} × {unit_price} = {expected}, "
                        f"а в строке {total}"
                    ),
                    severity=mismatch_severity,
                    line_name=name,
                )
            )

        purchase_unit = str(row.get("purchase_unit") or unit or "шт")
        purchase_quantity = qty(row.get("purchase_quantity") or quantity)

        lines.append(
            EstimateLine(
                sku=sku,
                category=_line_category(row),
                kind=str(row.get("kind") or ""),
                name=name,
                quantity=quantity,
                unit=unit,
                purchase_quantity=purchase_quantity,
                purchase_unit=purchase_unit,
                unit_price=unit_price,
                total=total,
                source=source,
                reason=_line_reason(row, price_ref),
                module_id=row.get("module_id"),
                door_index=row.get("door_index"),
                field=row.get("field"),
                price_item_id=price_ref.item_id if price_ref else row.get("price_item_id"),
            )
        )

    lines_total = money(sum((line.total for line in lines), Decimal(0)))
    totals = EstimateTotals.from_quote_totals(quote.get("totals"))

    if sku_missing_names:
        preview = ", ".join(sku_missing_names[:5])
        issues.append(
            EstimateIssue(
                code="sku_missing",
                message=(
                    f"SKU не задан у {len(sku_missing_names)} строк(и): {preview}"
                    + ("…" if len(sku_missing_names) > 5 else "")
                ),
                severity=WARNING,
            )
        )

    if not lines:
        issues.append(
            EstimateIssue(code="empty_estimate", message="Смета не содержит строк")
        )
    elif abs(lines_total - totals.purchase_cost) > TOTAL_TOLERANCE:
        issues.append(
            EstimateIssue(
                code="lines_total_mismatch",
                message=(
                    "Сумма строк не равна закупочной себестоимости: "
                    f"{lines_total} против {totals.purchase_cost}"
                ),
            )
        )

    # Дубли: одна и та же позиция в той же привязке дважды — двойной счёт.
    seen: dict[tuple, str] = {}
    for line in lines:
        key = (
            line.kind,
            line.name,
            line.unit,
            line.module_id,
            line.door_index,
            line.field,
        )
        if key in seen:
            issues.append(
                EstimateIssue(
                    code="duplicate_line",
                    message=(
                        f"Дубль строки «{line.name}»: позиция уже учтена как "
                        f"«{seen[key]}»"
                    ),
                    line_name=line.name,
                )
            )
        else:
            seen[key] = line.name

    # Финансовые инварианты: каждый блок отдельно, итог собирается из блоков.
    if not quote.get("totals"):
        issues.append(
            EstimateIssue(
                code="totals_missing",
                message="В снимке нет финансовой разбивки — утверждение невозможно",
            )
        )
    else:
        if abs(
            totals.purchase_cost + totals.work_cost - _subtotal_value(quote.get("totals"))
        ) > TOTAL_TOLERANCE:
            issues.append(
                EstimateIssue(
                    code="subtotal_mismatch",
                    message="Себестоимость + работы не равны subtotal",
                )
            )
        expected_base = (
            totals.purchase_cost + totals.work_cost + totals.profit + totals.salaries
        )
        bonus = money((quote.get("totals") or {}).get("designer_bonus_amount"))
        # FIN-02: бонус дизайнера не отключает проверку, а входит в формулу.
        expected_furniture = expected_base - totals.discount + bonus
        if abs(expected_furniture - totals.furniture_cash) > TOTAL_TOLERANCE:
            issues.append(
                EstimateIssue(
                    code="final_total_mismatch",
                    message=(
                        "Цена мебели не собирается из блоков: "
                        "себестоимость + работы + прибыль + зарплаты "
                        "− скидка + бонус дизайнера"
                    ),
                )
            )
        if abs(
            totals.furniture_cash + totals.delivery_client - totals.final_cash
        ) > TOTAL_TOLERANCE:
            issues.append(
                EstimateIssue(
                    code="cash_delivery_mismatch",
                    message="Итог наличными не равен цене мебели + доставка клиенту",
                )
            )

    policy_status = str(quote.get("policy_status") or (quote.get("policy") or {}).get("policy_status") or "")
    policy_version = str(quote.get("policy_version") or (quote.get("policy") or {}).get("version") or "")
    if not policy_version:
        issues.append(
            EstimateIssue(
                code="policy_version_missing",
                message="Не зафиксирована версия финансовой политики",
            )
        )
    if policy_status != "approved":
        issues.append(
            EstimateIssue(
                code="policy_not_approved",
                message=(
                    "Финансовая политика не утверждена "
                    f"({policy_status or 'неизвестно'}) — выпуск КП запрещён"
                ),
            )
        )

    catalog_version = catalog.version or str(quote.get("price_catalog_version") or "")
    if not catalog_version and legacy_catalog:
        issues.append(
            EstimateIssue(
                code="price_catalog_missing",
                message=(
                    "Снимок прайса не зафиксирован: SKU и версия прайса "
                    "не восстановимы из расчёта"
                ),
                severity=WARNING,
            )
        )

    return Estimate(
        quote_id=str(quote_id or quote.get("quote_id") or ""),
        lines=tuple(lines),
        totals=totals,
        policy_version=policy_version,
        policy_status=policy_status,
        price_catalog_version=catalog_version,
        issues=tuple(issues),
    )


def _subtotal_value(totals: Mapping[str, Any] | None) -> Decimal:
    totals = totals or {}
    return money(totals.get("subtotal") or 0)
