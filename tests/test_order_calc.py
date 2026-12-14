"""Заказ из нескольких изделий: общие расходы и совместный раскрой."""

from app.domain.parts import Part
from app.services.order_calc import OrderProduct, calculate_order, joint_nesting


def product(pid: str, room: str, parts: list[Part] | None = None) -> OrderProduct:
    return OrderProduct(
        id=pid, name=f"Изделие {pid}", room=room,
        material_cost=1000, edge_cost=100, facade_cost=500, hardware_cost=200,
        parts=parts or [],
    )


def part(name: str) -> Part:
    return Part(id=name, module_id="m", name=name, material="ЛДСП", width_mm=900,
                height_mm=400, thickness_mm=16, quantity=1)


def test_two_products_shared_costs_once() -> None:
    order = calculate_order([product("A", "Кухня"), product("B", "Спальня")])
    assert order.measurement == 2500
    assert order.delivery == 10_000
    assert order.shared[0]["amount"] == 2500
    assert order.shared[1]["amount"] == 10_000
    # CORE-04: замер входит в общий расчёт один раз (внутри total_base_cash),
    # доставка добавляется отдельной строкой без наценки.
    assert order.aggregate.measurement == 2500
    assert order.final_cash == round(order.aggregate.total_base_cash + 10_000, 2)
    assert order.aggregate.cost_price == 3600


def test_three_products_no_duplicate_common() -> None:
    order = calculate_order([product("A", "1"), product("B", "2"), product("C", "3")])
    assert len(order.shared) == 2
    assert order.measurement == 2500
    assert order.delivery == 10_000
    assert order.aggregate.cost_price == 5400


def test_pickup_and_trips_and_overrides() -> None:
    pickup = calculate_order([product("A", "1")], pickup=True)
    assert pickup.delivery == 0
    trips = calculate_order([product("A", "1")], trips=2)
    assert trips.delivery == 20_000
    override = calculate_order([product("A", "1")], pickup=True, delivery_override=3500)
    assert override.delivery == 3500
    measured = calculate_order([product("A", "1")], measurement_override=0)
    assert measured.measurement == 0


def test_joint_nesting_shares_sheet() -> None:
    parts = [part("p1"), part("p2")]
    products = [OrderProduct("A", "A", parts=[parts[0]]), OrderProduct("B", "B", parts=[parts[1]])]
    joints = joint_nesting(products, {"ЛДСП": (1200, 1000)})
    assert len(joints) == 1
    assert joints[0].sheets == 1
    assert joints[0].parts == 2
