"""Расчёт заказа из нескольких изделий.

Расчёт по изделию остаётся в `cost_calc`; здесь агрегируются компоненты,
совместный раскрой и общие расходы. Общие расходы добавляются один раз.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part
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


@dataclass
class JointNesting:
    """Совместный раскрой по материалу/толщине/декору."""

    material: str
    thickness_mm: float
    parts: int
    sheets: int
    used_area_m2: float
    waste_percent: float
    remnant_area_m2: float = 0.0
    technological_waste_m2: float = 0.0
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

    def as_dict(self) -> dict[str, Any]:
        return {
            "products": [{"id": p.id, "name": p.name, "room": p.room} for p in self.products],
            "aggregate": {
                "cost_price": self.aggregate.cost_price,
                "subtotal": self.aggregate.subtotal,
                "profit": self.aggregate.profit,
                "total_base_cash": self.aggregate.total_base_cash,
            },
            "measurement": self.measurement,
            "delivery": self.delivery,
            "trips": self.trips,
            "pickup": self.pickup,
            "shared": self.shared,
            "joint_nesting": [n.__dict__ for n in self.joint_nesting],
            "final_cash": self.final_cash,
            "final_noncash": self.final_noncash,
        }


def joint_nesting(products: list[OrderProduct], sheet_sizes: dict[str, tuple[int, int]] | None = None, *, grain_locked: bool = False) -> list[JointNesting]:
    """Оптимизация раскроя по всем изделиям, не по отдельности.

    Группировка: материал + толщина (декор передаётся в material).
    """
    groups: dict[tuple[str, float], list[Part]] = {}
    for product in products:
        for part in product.parts:
            key = (str(part.material), float(part.thickness_mm))
            groups.setdefault(key, []).append(part)
    result: list[JointNesting] = []
    for (material, thickness), parts in groups.items():
        nest = nest_parts_guillotine(parts, sheet_sizes=sheet_sizes, grain_locked=grain_locked)
        layout = [
            {"sheet": sheet.sheet_index, "x": p.x_mm, "y": p.y_mm, "w": p.width_mm,
             "h": p.height_mm, "part": p.name, "rotated": p.rotated}
            for sheet in nest.layouts for p in sheet.parts
        ]
        sheet = (sheet_sizes or {}).get(material, (2800, 2070))
        unused_area = sheet[0] * sheet[1] / 1_000_000 * nest.sheets_count - nest.used_area_m2
        result.append(JointNesting(
            material=material, thickness_mm=thickness, parts=sum(p.quantity for p in parts),
            sheets=nest.sheets_count, used_area_m2=nest.used_area_m2, waste_percent=nest.waste_percent,
            remnant_area_m2=round(max(0.0, unused_area), 4),
            technological_waste_m2=0.0, layout=layout,
        ))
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
    material_cost_override: float | None = None,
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

    aggregate = calculate_cost(
        material_cost=(
            material_cost_override
            if material_cost_override is not None
            else sum(p.material_cost for p in products)
        ),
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
    return OrderTotals(
        products=products, aggregate=aggregate, measurement=measurement, delivery=delivery,
        trips=trips, pickup=pickup, shared=shared,
        joint_nesting=joint_nesting(products, sheet_sizes),
        final_cash=aggregate.final_cash, final_noncash=aggregate.final_noncash,
    )


def product_from_result(result: Any, product_id: str = "P01", name: str = "Изделие", room: str = "") -> OrderProduct:
    """Компоненты существующего результата -> изделие заказа.

    `calculate_full_cost` остаётся калькулятором компонентов; финальные
    общие расходы формирует только OrderTotals.
    """
    b = result.cost_breakdown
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
    )
