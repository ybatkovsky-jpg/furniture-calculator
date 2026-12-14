"""Сквозной заказ квартиры и единый заказной путь."""

from pathlib import Path

from app.domain.parts import Part
from app.services.order_calc import (
    Customer,
    DetailNode,
    ModuleNode,
    OrderProduct,
    ProjectHierarchy,
    Property,
    Room,
    calculate_order,
    calculate_single_order,
    joint_nesting,
)
from app.services.order_export import kp_dict, write_excel


def product(pid: str, room: str, parts: list[Part] | None = None) -> OrderProduct:
    return OrderProduct(pid, pid.title(), room, material_cost=1000, edge_cost=100,
                        facade_cost=500, hardware_cost=200, parts=parts or [])


def base_parts() -> list[Part]:
    dims = [(520, 704)] * 2 + [(650, 520)] + [(618, 80)] * 2 + [(618, 50)]
    return [Part(f"p{i}", "m", f"p{i}", "ЛДСП", w, h, 16) for i, (w, h) in enumerate(dims)]


def test_single_product_uses_order_path() -> None:
    one = calculate_single_order(product("A", "Кухня"))
    same = calculate_order([product("A", "Кухня")])
    assert one.final_cash == same.final_cash
    assert one.measurement == 2500
    assert one.aggregate.total_base_cash + 2500 + 10000 == one.final_cash


def test_apartment_four_products_shared_once() -> None:
    products = [product("Кухня", "Кухня"), product("Шкаф", "Спальня"),
                product("Тумба", "Прихожая"), product("Стол", "Кухня")]
    order = calculate_order(products)
    assert len(order.products) == 4
    assert sum(1 for row in order.shared if row["name"] == "Замер объекта") == 1
    assert sum(1 for row in order.shared if row["name"] == "Доставка") == 1
    assert order.final_cash == order.aggregate.total_base_cash + 12500


def test_hierarchy() -> None:
    c = Customer("C1", "Клиент")
    p = Property("P1", c.id, "Объект")
    r = Room("R1", p.id, "Кухня")
    h = ProjectHierarchy(c, p, [r], ["Кухня"], [ModuleNode("M1", "Кухня", "lower_base")],
                         [DetailNode("D1", "M1", "Дно")])
    assert h.as_dict()["rooms"][0]["name"] == "Кухня"
    assert h.as_dict()["details"][0]["name"] == "Дно"


def test_joint_map_three_bases_one_sheet() -> None:
    products = [OrderProduct(f"B{n}", "Тумба", "Кухня", parts=base_parts()) for n in range(3)]
    joints = joint_nesting(products, {"ЛДСП": (2800, 2070)})
    assert len(joints) == 1
    assert joints[0].parts == 18
    assert joints[0].sheets == 1
    assert joints[0].layout
    assert joints[0].remnant_area_m2 > 0


def test_exports_do_not_duplicate_shared(tmp_path: Path) -> None:
    order = calculate_order([product("A", "Кухня"), product("B", "Спальня")])
    payload = kp_dict(order)
    assert round(sum(line["amount"] for line in payload["lines"] if line["name"] != "ИТОГО"), 2) == order.final_cash
    path = write_excel(order, tmp_path / "order.xlsx")
    assert path.exists()


def test_order_store_versions(tmp_path: Path, monkeypatch) -> None:
    import app.services.order_store as store
    monkeypatch.setattr(store, "STORE", tmp_path / "orders.json")
    saved = store.save_order(None, [{"id": "P1", "name": "Тумба"}], totals={"final_cash": 100},
                             price_version="price-1", policy_version="1.0")
    oid = saved["id"]
    store.save_order(oid, [{"id": "P1", "name": "Тумба 650"}], totals={"final_cash": 110},
                     price_version="price-1", policy_version="1.0", reason="edit")
    assert store.load_order(oid)["totals"]["final_cash"] == 110
    assert len(store.list_versions(oid)) == 2


def test_same_order_exact_across_exports() -> None:
    from openpyxl import load_workbook
    items = [product("A", "Кухня"), product("B", "Спальня")]
    a = calculate_order(items)
    b = calculate_order(items)
    assert a.final_cash == b.final_cash
    assert round(sum(x["amount"] for x in kp_dict(a)["lines"] if x["name"] != "ИТОГО"), 2) == a.final_cash
    path = write_excel(a, Path("temp") / "order_identity.xlsx")
    wb = load_workbook(path, data_only=True)
    values = [row[2] for row in wb.active.iter_rows(values_only=True) if row and row[0] == "Наличными"]
    assert values and values[0] == a.final_cash
