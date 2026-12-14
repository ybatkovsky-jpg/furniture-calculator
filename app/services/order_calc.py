"""Расчёт заказа из нескольких изделий.

Расчёт по изделию остаётся в `cost_calc`; здесь агрегируются компоненты,
совместный раскрой и общие расходы. Общие расходы добавляются один раз.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

from app.domain.nesting import SAW_KERF_MM, nest_parts_guillotine
from app.domain.parts import Part, material_group
from app.services.cost_calc import CostBreakdown, DiscountInfo, calculate_cost


@dataclass
class Customer:
    id: str
    name: str


@dataclass
class Property:
    id: str
    customer_id: str
    address: str = ""


@dataclass
class Room:
    id: str
    property_id: str
    name: str


@dataclass
class ModuleNode:
    id: str
    product_id: str
    kind: str
    width_mm: int = 0
    height_mm: int = 0
    depth_mm: int = 0


@dataclass
class DetailNode:
    id: str
    module_id: str
    name: str
    width_mm: int = 0
    height_mm: int = 0
    material: str = ""


@dataclass
class ProjectHierarchy:
    customer: Customer
    property: Property
    rooms: list[Room] = field(default_factory=list)
    products: list[str] = field(default_factory=list)
    modules: list[ModuleNode] = field(default_factory=list)
    details: list[DetailNode] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "customer": self.customer.__dict__,
            "property": self.property.__dict__,
            "rooms": [r.__dict__ for r in self.rooms],
            "products": self.products,
            "modules": [m.__dict__ for m in self.modules],
            "details": [d.__dict__ for d in self.details],
        }


@dataclass
class OrderProduct:
    """Одно изделие в заказе; стоимости — без общих расходов заказа."""

    id: str
    name: str
    room: str = ""
    material_cost: float = 0.0
    edge_cost: float = 0.0
    facade_cost: float = 0.0
    hardware_cost: float = 0.0
    glass_cost: float = 0.0
    lighting_cost: float = 0.0
    countertop_cost: float = 0.0
    accessories_cost: float = 0.0
    subcontractor_cost: float = 0.0
    fastener_cost: float = 0.0
    parts: list[Part] = field(default_factory=list)
    # CORE-01: цена листа и формат для совместного раскроя.
    sheet_prices: dict[str, float] = field(default_factory=dict)
    sheet_sizes: dict[str, tuple[int, int]] = field(default_factory=dict)
    # Стоимость листовых материалов из одиночного расчёта (для 1 изделия).
    sheet_cost: float = 0.0
    grain_locked: bool = False
    can_issue_kp: bool = True
    blocking_reasons: list[str] = field(default_factory=list)


@dataclass
class JointNesting:
    """Совместный раскрой по материалу/толщине/декору."""

    material: str
    thickness_mm: float
    parts: int
    sheets: int
    used_area_m2: float
    waste_percent: float
    decor: str = ""
    material_id: str = ""
    sheet_format: str = ""
    unplaced: int = 0
    remnant_area_m2: float = 0.0
    technological_waste_m2: float = 0.0
    sheet_area_m2: float = 0.0
    parts_area_m2: float = 0.0
    sheets_cost: float = 0.0
    layout: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class OrderTotals:
    products: list[OrderProduct]
    aggregate: CostBreakdown
    measurement: float
    delivery: float
    trips: int
    pickup: bool
    shared: list[dict[str, Any]]
    joint_nesting: list[JointNesting]
    final_cash: float
    final_noncash: float
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    can_issue_kp: bool = True
    blocking_reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        product_fields = (
            "id", "name", "room", "material_cost", "edge_cost", "facade_cost",
            "hardware_cost", "glass_cost", "lighting_cost", "countertop_cost",
            "accessories_cost", "subcontractor_cost", "fastener_cost",
        )
        return {
            "products": [
                {name: getattr(product, name) for name in product_fields}
                for product in self.products
            ],
            "aggregate": asdict(self.aggregate),
            "measurement": self.measurement,
            "delivery": self.delivery,
            "trips": self.trips,
            "pickup": self.pickup,
            "shared": self.shared,
            "joint_nesting": [n.__dict__ for n in self.joint_nesting],
            "final_cash": self.final_cash,
            "final_noncash": self.final_noncash,
            "can_issue_kp": self.can_issue_kp,
            "blocking_reasons": self.blocking_reasons,
            "notes": self.notes,
        }


def _lookup(
    mapping: dict[str, Any],
    material: str,
    material_id: str,
    decor: str,
    sheet_format: str = "",
) -> Any:
    for key in (
        material_id,
        f"{material_id}|{sheet_format}" if material_id and sheet_format else "",
        f"{material}|{decor}",
        f"{material}|{sheet_format}" if sheet_format else "",
        material,
    ):
        if key and key in mapping:
            return mapping[key]
    return None


def order_totals_from_snapshot(data: dict[str, Any]) -> OrderTotals:
    """Восстановить OrderTotals из неизменяемого снимка версии/утверждения.

    CORE-03: Excel/PDF/DOCX/КП по утверждённому заказу строятся из этого
    снимка, а не из текущего пересчёта.
    """
    aggregate_data = data.get("aggregate") or {}
    aggregate_names = {item.name for item in fields(CostBreakdown)}
    aggregate = CostBreakdown(
        **{
            key: value
            for key, value in aggregate_data.items()
            if key in aggregate_names
        }
    )
    product_names = set(OrderProduct.__dataclass_fields__)
    products = [
        OrderProduct(
            **{
                key: value
                for key, value in row.items()
                if key in product_names and key != "parts"
            }
        )
        for row in data.get("products") or []
    ]
    joint_names = set(JointNesting.__dataclass_fields__)
    joints = [
        JointNesting(
            **{key: value for key, value in row.items() if key in joint_names}
        )
        for row in data.get("joint_nesting") or []
    ]
    return OrderTotals(
        products=products,
        aggregate=aggregate,
        measurement=float(data.get("measurement") or 0),
        delivery=float(data.get("delivery") or 0),
        trips=int(data.get("trips") or 1),
        pickup=bool(data.get("pickup")),
        shared=list(data.get("shared") or []),
        joint_nesting=joints,
        final_cash=float(data.get("final_cash") or 0),
        final_noncash=float(data.get("final_noncash") or 0),
        warnings=list(data.get("warnings") or []),
        notes=list(data.get("notes") or []),
        can_issue_kp=bool(data.get("can_issue_kp", True)),
        blocking_reasons=list(data.get("blocking_reasons") or []),
    )


def joint_nesting(
    products: list[OrderProduct],
    sheet_sizes: dict[str, tuple[int, int]] | None = None,
    *,
    grain_locked: bool = False,
    sheet_prices: dict[str, float] | None = None,
) -> list[JointNesting]:
    """Совместный раскрой по всем изделиям до расчёта стоимости (CORE-01).

    CORE-02: группа — конкретный артикул (`material_id`), декор, толщина и
    формат листа. Общее имя «ЛДСП» больше не объединяет разные материалы.
    Фасады, стекло и столешницы в листовой раскрой не входят.
    """
    import copy

    groups: dict[tuple[str, str, str, float, str], list[Part]] = {}
    for product in products:
        for part in product.parts:
            group = material_group(part.material)
            if group not in {"ЛДСП", "ХДФ"}:
                continue
            material_id = str(getattr(part, "material_id", "") or "")
            decor = str(getattr(part, "decor", "") or "")
            part_format = str(getattr(part, "sheet_format", "") or "")
            sheet = _lookup(
                sheet_sizes or {}, group, material_id, decor, part_format
            )
            if sheet is None:
                sheet = (2800, 2070)
            sheet_format = part_format or f"{int(sheet[0])}x{int(sheet[1])}"
            key = (group, material_id, decor, float(part.thickness_mm), sheet_format)
            groups.setdefault(key, []).append(part)

    result: list[JointNesting] = []
    prices = sheet_prices or {}
    for (material, material_id, decor, thickness, sheet_format), parts in groups.items():
        sheet = _lookup(
            sheet_sizes or {}, material, material_id, decor, sheet_format
        ) or (2800, 2070)
        # Уникальный ключ группы, чтобы nesting не смешал форматы одного ЛДСП.
        nest_key = f"{material}|{material_id}|{decor}|{thickness}|{sheet_format}"
        nest_parts: list[Part] = []
        for part in parts:
            clone = copy.copy(part)
            clone.material_group = nest_key  # type: ignore[attr-defined]
            nest_parts.append(clone)
        nest = nest_parts_guillotine(
            nest_parts,
            sheet_sizes={nest_key: (int(sheet[0]), int(sheet[1]))},
            grain_locked=grain_locked,
        )
        layout = [
            {"sheet": sheet_row.sheet_index, "x": p.x_mm, "y": p.y_mm,
             "w": p.width_mm, "h": p.height_mm, "part": p.name,
             "rotated": p.rotated}
            for sheet_row in nest.layouts for p in sheet_row.parts
        ]
        sheet_area = sheet[0] * sheet[1] / 1_000_000 * nest.sheets_count
        parts_area = round(
            sum(p.width_mm * p.height_mm * p.quantity for p in parts) / 1_000_000,
            4,
        )
        kerf_area = round(
            sum(2 * (p.width_mm + p.height_mm) * p.quantity for p in parts)
            * SAW_KERF_MM
            / 1_000_000,
            4,
        )
        unused_area = max(0.0, sheet_area - nest.used_area_m2)
        technological_waste = min(unused_area, kerf_area)
        remnant = max(0.0, unused_area - technological_waste)
        price = _lookup(prices, material, material_id, decor, sheet_format) or 0
        result.append(JointNesting(
            material=material, thickness_mm=thickness, decor=decor,
            material_id=material_id, sheet_format=sheet_format,
            unplaced=len(nest.unplaced),
            parts=sum(p.quantity for p in parts),
            sheets=nest.sheets_count, used_area_m2=nest.used_area_m2,
            waste_percent=nest.waste_percent,
            remnant_area_m2=round(remnant, 4),
            technological_waste_m2=round(technological_waste, 4),
            sheet_area_m2=round(sheet_area, 4),
            parts_area_m2=parts_area,
            sheets_cost=round(nest.sheets_count * float(price), 2),
            layout=layout,
        ))
    return result
    return result


def calculate_single_order(product: OrderProduct, **kwargs: Any) -> OrderTotals:
    """Любое одиночное изделие — заказ из одного изделия (общий путь)."""
    return calculate_order([product], **kwargs)


def calculate_order(
    products: list[OrderProduct],
    *,
    trips: int = 1,
    delivery_per_trip: float = 10_000.0,
    pickup: bool = False,
    delivery_override: float | None = None,
    measurement_fee: float = 2_500.0,
    measurement_override: float | None = None,
    sheet_sizes: dict[str, tuple[int, int]] | None = None,
    discount: DiscountInfo | None = None,
    policy: Any | None = None,
    profit_rate: float | None = None,
) -> OrderTotals:
    """Свести изделия в один заказ.

    CORE-04: финальные деньги считает **один** `calculate_cost` — тот же,
    что и у одиночного расчёта. Замер и доставка передаются в него сразу,
    а не добавляются повторно сверху; `apply_order_totals` больше не нужен.
    Общие расходы (замер, доставка) входят в заказ ровно один раз.
    """
    if not products:
        raise ValueError("заказ без изделий")
    if trips < 0:
        raise ValueError("число рейсов не может быть отрицательным")

    from app.services.pricing_policy import coerce_policy

    resolved_policy = coerce_policy(policy)
    measurement = measurement_fee if measurement_override is None else measurement_override
    if delivery_override is not None:
        delivery = delivery_override
    elif pickup:
        delivery = 0.0
    else:
        delivery = delivery_per_trip * trips

    policy_kwargs = resolved_policy.as_cost_kwargs()
    # Суммы замера/доставки заказа важнее значений политики по умолчанию.
    policy_kwargs.pop("measurement_fee", None)
    policy_kwargs.pop("delivery_fee_client", None)
    if profit_rate is not None:
        policy_kwargs["profit_rate"] = profit_rate

    warnings: list[str] = []
    notes: list[str] = []
    material_conflicts: list[str] = []

    def _put(mapping: dict[str, Any], key: str, value: Any, label: str) -> None:
        if not key:
            return
        if key in mapping and mapping[key] != value:
            material_conflicts.append(
                f"Конфликт {label} для «{key}»: {mapping[key]!r} и {value!r}"
            )
            return
        mapping[key] = value

    merged_sizes: dict[str, tuple[int, int]] = {}
    for material, size in (sheet_sizes or {}).items():
        _put(merged_sizes, material, size, "формата листа")
    merged_prices: dict[str, float] = {}
    for product in products:
        for material, size in product.sheet_sizes.items():
            _put(merged_sizes, material, size, "формата листа")
        for material, price in product.sheet_prices.items():
            _put(merged_prices, material, price, "цены листа")

    joint_products = [
        product for product in products
        if product.parts and product.sheet_prices
    ]
    joint_ids = {id(product) for product in joint_products}
    fallback_products = [
        product for product in products if id(product) not in joint_ids
    ]

    # CORE-01: совместный раскрой только для изделий с полным набором цен.
    # Изделия с деталями, но без цен, в раскрой не попадают: иначе их
    # материал посчитался бы и в joint_cost, и в material_cost (двойной учёт).
    joints = joint_nesting(
        joint_products,
        merged_sizes,
        grain_locked=any(product.grain_locked for product in joint_products),
        sheet_prices=merged_prices,
    )
    joint_cost = round(sum(group.sheets_cost for group in joints), 2)
    if material_conflicts:
        warnings.extend(material_conflicts)
    can_price_joint = (
        len(products) > 1
        and bool(joint_products)
        and bool(joints)
        and all(group.sheets_cost > 0 for group in joints)
    )
    if can_price_joint:
        # CORE-01: изделия с деталировкой — по совместному раскрою; изделия
        # без деталировки/цен — по своей предварительной стоимости, без потери.
        material_cost = joint_cost + sum(
            product.material_cost for product in fallback_products
        )
        if fallback_products:
            notes.append(
                "Смешанный заказ: изделия без деталировки взяты по предварительной "
                "стоимости, с деталировкой — по совместному раскрою"
            )
    else:
        material_cost = sum(product.material_cost for product in products)
        if len(products) > 1 and any(product.parts for product in products):
            warnings.append(
                "Совместный раскрой не оценён: нет цены листа по одной из групп — "
                "использована сумма предварительных стоимостей изделий"
            )

    aggregate = calculate_cost(
        material_cost=material_cost,
        edge_cost=sum(p.edge_cost for p in products),
        facade_cost=sum(p.facade_cost for p in products),
        hardware_cost=sum(p.hardware_cost for p in products),
        glass_cost=sum(p.glass_cost for p in products),
        lighting_cost=sum(p.lighting_cost for p in products),
        countertop_cost=sum(p.countertop_cost for p in products),
        accessories_cost=sum(p.accessories_cost for p in products),
        subcontractor_cost=sum(p.subcontractor_cost for p in products),
        fastener_cost=sum(p.fastener_cost for p in products),
        measurement_fee=measurement,
        delivery_fee_client=delivery,
        discount=discount,
        **policy_kwargs,
    )
    shared = [
        {"name": "Замер объекта", "amount": measurement},
        {"name": "Доставка", "amount": delivery, "trips": trips, "pickup": pickup},
    ]
    blocking_reasons = list(warnings)
    unplaced = sum(group.unplaced for group in joints)
    if unplaced:
        blocking_reasons.append(
            f"Совместный раскрой: {unplaced} деталей не размещены — КП запрещено"
        )
    if aggregate.below_cost:
        blocking_reasons.append(
            "Цена ниже минимальной прибыльности: требуется согласование"
        )
    for product in products:
        if not product.can_issue_kp:
            reasons = list(product.blocking_reasons) or [
                f"изделие «{product.name}» заблокировано"
            ]
            blocking_reasons.extend(reasons)
    blocking_reasons = list(dict.fromkeys(blocking_reasons))
    return OrderTotals(
        products=products, aggregate=aggregate, measurement=measurement, delivery=delivery,
        trips=trips, pickup=pickup, shared=shared,
        joint_nesting=joints,
        final_cash=aggregate.final_cash, final_noncash=aggregate.final_noncash,
        warnings=warnings,
        notes=notes,
        can_issue_kp=not blocking_reasons,
        blocking_reasons=blocking_reasons,
    )


def product_from_result(result: Any, product_id: str = "P01", name: str = "Изделие", room: str = "") -> OrderProduct:
    """Компоненты и деталировка результата -> изделие заказа (CORE-02).

    `calculate_full_cost` остаётся калькулятором компонентов; заказ получает
    реальные `Part` (размеры, толщина, материал, текстура, кромка) и цены
    листов, чтобы совместный раскрой считался по деталям, а не по деньгам.
    """
    b = result.cost_breakdown
    parts: list[Part] = []
    for module_bom in getattr(result, "bom", []) or []:
        parts.extend(getattr(module_bom, "parts", []) or [])

    sheet_prices: dict[str, float] = {}
    conflicts: list[str] = []

    def _put(mapping: dict[str, Any], key: str, value: Any, label: str) -> None:
        if not key:
            return
        if key in mapping and mapping[key] != value:
            conflicts.append(
                f"Конфликт {label} для «{key}»: {mapping[key]!r} и {value!r}"
            )
            return
        mapping[key] = value

    for line in getattr(result, "lines", []) or []:
        if getattr(line, "kind", "") not in {"ldsp", "hdf"}:
            continue
        if str(getattr(line, "unit", "")) != "лист":
            continue
        price = float(getattr(line, "unit_price", 0) or 0)
        if price <= 0:
            continue
        group = material_group(getattr(line, "name", ""))
        decor = str(getattr(line, "name", "") or "")
        item_id = str(getattr(line, "price_item_id", "") or "")
        _put(sheet_prices, group, price, "цены листа")
        if decor:
            _put(sheet_prices, f"{group}|{decor}", price, "цены листа")
        if item_id:
            _put(sheet_prices, item_id, price, "цены листа")

    sheet_sizes: dict[str, tuple[int, int]] = {}
    nesting = getattr(result, "nesting", None)
    for layout in getattr(nesting, "layouts", []) or []:
        group = material_group(getattr(layout, "material", ""))
        size = (int(layout.width_mm), int(layout.height_mm))
        _put(sheet_sizes, group, size, "формата листа")
        _put(sheet_sizes, f"{group}|{size[0]}x{size[1]}", size, "формата листа")

    for part in parts:
        group = material_group(part.material)
        base_price = (
            sheet_prices.get(f"{group}|{part.decor}")
            or sheet_prices.get(group)
        )
        if base_price and part.material_id and part.sheet_format:
            _put(
                sheet_prices,
                f"{part.material_id}|{part.sheet_format}",
                float(base_price),
                "цены листа",
            )

    can_issue = bool(getattr(result, "can_issue_kp", True))
    reasons = list(getattr(result, "blocking_reasons", []) or [])
    if conflicts:
        can_issue = False
        reasons.extend(conflicts)
    if not can_issue and not reasons:
        reasons = (
            list(getattr(result, "missing_prices", []) or [])
            or list(getattr(result, "warnings", []) or [])
            or ["расчёт изделия заблокирован"]
        )

    return OrderProduct(
        id=product_id, name=name, room=room,
        material_cost=float(getattr(b, "material_cost", 0)),
        edge_cost=float(getattr(b, "edge_cost", 0)),
        facade_cost=float(getattr(b, "facade_cost", 0)),
        hardware_cost=float(getattr(b, "hardware_cost", 0)),
        glass_cost=float(getattr(b, "glass_cost", 0)),
        lighting_cost=float(getattr(b, "lighting_cost", 0)),
        countertop_cost=float(getattr(b, "countertop_cost", 0)),
        accessories_cost=float(getattr(b, "accessories_cost", 0)),
        subcontractor_cost=float(getattr(b, "subcontractor_cost", 0)),
        fastener_cost=float(getattr(b, "fastener_cost", 0)),
        parts=parts,
        sheet_prices=sheet_prices,
        sheet_sizes=sheet_sizes,
        sheet_cost=float(getattr(b, "material_cost", 0)),
        grain_locked=bool(getattr(result, "grain_locked", False)),
        can_issue_kp=can_issue,
        blocking_reasons=reasons,
    )
