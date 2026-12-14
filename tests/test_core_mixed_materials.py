"""CORE-01/CORE-02/REC-01: смешанный заказ, материалы по артикулу, блокировки."""

from __future__ import annotations

from app.domain.parts import Part
from app.services.calc_engine import calculate_full_cost
from app.services.cost_calc import DiscountInfo
from app.services.order_calc import (
    OrderProduct,
    calculate_order,
    joint_nesting,
    product_from_result,
)

MODULES = [{
    "type": "lower_base", "width_mm": 600, "height_mm": 820, "depth_mm": 560,
    "details": [
        {"width_mm": 596, "height_mm": 716, "material": "ЛДСП EGGER"},
        {"width_mm": 596, "height_mm": 100, "material": "ЛДСП EGGER"},
    ],
    "facades": [{"width_mm": 596, "height_mm": 716}],
}]
MATERIALS = {
    "ldsp": {"id": 11, "name": "ЛДСП EGGER", "price": 5600, "price_unit": "лист"},
    "facades": {"name": "ПВХ", "price": 6800, "price_unit": "м²"},
    "edge": {"thickness": "0.8", "price": 50},
}
HARDWARE = {"hinges": {"price": 150, "brand": "FIRMAX"}, "handles": {"price": 250}}


def _product():
    result = calculate_full_cost(
        MODULES, MATERIALS, HARDWARE, [], price_book={"hdf": 1380}
    )
    return product_from_result(result)


def _part(name: str, *, material_id: str, decor: str, fmt: str,
          width: int = 500, height: int = 500, thickness: float = 16.0) -> Part:
    return Part(
        id=name, module_id="m", name=name, material="ЛДСП",
        width_mm=width, height_mm=height, thickness_mm=thickness,
        material_id=material_id, decor=decor, sheet_format=fmt,
    )


def test_mixed_order_keeps_preliminary_product_cost() -> None:
    """CORE-01: изделие без деталировки не теряется при совместном раскрое."""
    detailed = _product()
    manual = OrderProduct(
        id="M1", name="Ручное изделие", material_cost=1000,
        edge_cost=100, facade_cost=500, hardware_cost=0,
    )
    order = calculate_order([detailed, manual])
    expected = sum(group.sheets_cost for group in order.joint_nesting) + 1000
    assert order.aggregate.material_cost == expected
    assert order.aggregate.material_cost >= 1000
    assert order.notes


def test_different_materials_are_not_merged_by_ldsp_name() -> None:
    """CORE-02: артикул/декор/толщина/формат — разные группы раскроя."""
    a = _part("A", material_id="ART-A", decor="Дуб", fmt="2750x1830")
    b = _part("B", material_id="ART-B", decor="Венге", fmt="2800x2070")
    p1 = OrderProduct(id="P1", name="A", parts=[a])
    p2 = OrderProduct(id="P2", name="B", parts=[b])
    joints = joint_nesting(
        [p1, p2],
        sheet_sizes={
            "ART-A": (2750, 1830),
            "ART-B": (2800, 2070),
        },
        sheet_prices={"ART-A": 5000, "ART-B": 7000},
    )
    assert len(joints) == 2
    assert {group.material_id for group in joints} == {"ART-A", "ART-B"}
    assert {group.sheet_format for group in joints} == {"2750x1830", "2800x2070"}
    assert sum(group.sheets_cost for group in joints) == 12_000


def test_same_material_id_different_thickness_is_separate() -> None:
    a = _part("A", material_id="ART-A", decor="Дуб", fmt="2750x1830", thickness=16)
    b = _part("B", material_id="ART-A", decor="Дуб", fmt="2750x1830", thickness=10)
    p1 = OrderProduct(id="P1", name="A", parts=[a])
    p2 = OrderProduct(id="P2", name="B", parts=[b])
    joints = joint_nesting(
        [p1, p2],
        sheet_sizes={"ART-A": (2750, 1830)},
        sheet_prices={"ART-A": 5000},
    )
    assert len(joints) == 2
    assert {group.thickness_mm for group in joints} == {10.0, 16.0}


def test_joint_unplaced_blocks_kp() -> None:
    """REC-01: неразмещённые детали совместного раскроя блокируют КП."""
    big = _part("Big", material_id="ART-A", decor="Дуб", fmt="1000x1000",
                width=3000, height=1000)
    product = OrderProduct(id="P1", name="Big", material_cost=5000, parts=[big])
    order = calculate_order([product], sheet_sizes={"ART-A": (2750, 1830)})
    assert any(group.unplaced for group in order.joint_nesting)
    assert order.can_issue_kp is False
    assert any("не размещены" in reason for reason in order.blocking_reasons)


def test_below_cost_blocks_order_kp() -> None:
    """REC-01: цена ниже минимальной прибыльности блокирует КП."""
    product = _product()
    order = calculate_order(
        [product],
        discount=DiscountInfo(discount_type="percent", discount_value=90),
    )
    assert order.aggregate.below_cost is True
    assert order.can_issue_kp is False
    assert any("прибыльност" in reason.lower() for reason in order.blocking_reasons)
