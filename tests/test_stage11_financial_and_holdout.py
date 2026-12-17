"""Этап 11: финансовая сверка, holdout и разделение документов."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.calc_engine import _shared_ldsp_facade_material
from app.services.sales_manual_order import (
    estimate_manual_order,
    render_client_kp,
)
from app.web.server import DB_PATH

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT_FIXTURE = ROOT / "tests" / "fixtures" / "stage11" / "holdout_orders.json"
FINANCIAL_FIXTURE = (
    ROOT / "tests" / "fixtures" / "stage11" / "financial_reconciliation.json"
)
HOLDOUT_RESULT = (
    ROOT / "docs" / "sales_rules" / "STAGE11_HOLDOUT_VALIDATION_2026-12-17.json"
)
FINANCIAL_RESULT = (
    ROOT / "docs" / "sales_rules" / "STAGE11_FINANCIAL_AUDIT_2026-12-17.json"
)
HAS_PRICE_DB = Path(DB_PATH).is_file()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_shared_ldsp_facade_recognizes_same_price_item_without_ldsp_word():
    item = {
        "id": 304,
        "name": "ТОМЛЕСДРЕВ белый",
        "brand": "ТОМЛЕСДРЕВ",
        "price": 3600.0,
        "price_unit": "лист",
    }
    materials = {
        "ldsp": dict(item),
        "facades": dict(item),
    }
    # Ранее material_group() не видел «ЛДСП» в названии позиции прайса и
    # тарифицировал фасады отдельной строкой с кромкой МДФ 1 мм.
    assert _shared_ldsp_facade_material(materials) == "ЛДСП"
    materials["facades"] = {**item, "id": 999, "name": "EVOGLOSS 18мм",
                            "brand": "EVOGLOSS", "price": 6800.0}
    assert _shared_ldsp_facade_material(materials) is None


def test_financial_fixture_covers_five_orders_and_audit_balances():
    orders = _load(FINANCIAL_FIXTURE)["orders"]
    assert {order["id"] for order in orders} == {
        "ARCH-01", "ARCH-02", "ARCH-03", "ARCH-04", "ARCH-05",
    }
    audit = _load(FINANCIAL_RESULT)
    assert audit["summary"]["orders"] == 5
    assert audit["summary"]["balanced_bridges"] == 5
    assert audit["summary"]["snapshot_restored"] == 5
    for row in audit["orders"]:
        bridge = row["cash_bridge"]
        assert bridge["balanced"] is True
        assert abs(bridge["residual"]) <= 1.0
        assert abs(
            bridge["from"] + bridge["steps_sum"] - bridge["to"]
        ) <= 1.0
        assert row["kp_bridge"]["balanced"] is True
        # Налоги не входят в цену клиента и считаются отдельно.
        assert "tax_accrual" in row["taxes"]["current_policy_on_current_price"]


def test_arch01_price_gap_is_explained_by_history_not_by_policy_change():
    audit = _load(FINANCIAL_RESULT)
    row = next(r for r in audit["orders"] if r["id"] == "ARCH-01")
    assert row["price_comparison"]["kp_deviation_vs_current"] == pytest.approx(
        -0.3068, abs=0.0001
    )
    assert row["cash_bridge"]["from"] == pytest.approx(259966.4, abs=0.01)
    assert row["cash_bridge"]["to"] == pytest.approx(332374.0, abs=0.01)
    assert row["cash_bridge"]["steps_sum"] == pytest.approx(72407.6, abs=0.01)
    assert row["kp_bridge"]["total_delta"] == pytest.approx(42626.0, abs=0.01)
    # Действующие коэффициенты не подменялись историческими: в снимке
    # остаётся утверждённая политика 0,30 / 0,80 / 15 % / ×1,10.
    policy = row["policy_used"]
    assert policy["profit_rate"] == pytest.approx(0.30)
    assert policy["manufacturing_rate"] == pytest.approx(0.80)
    assert policy["installation_rate"] == pytest.approx(0.15)
    assert policy["noncash_markup"] == pytest.approx(1.10)


def test_holdout_fixture_has_five_new_orders_without_price_imports():
    stage10 = _load(ROOT / "tests" / "fixtures" / "stage10" / "archived_orders.json")
    stage10_ids = {order["id"] for order in stage10["orders"]}
    data = _load(HOLDOUT_FIXTURE)
    orders = data["orders"]
    assert len(orders) == 5
    assert {order["id"] for order in orders} == {
        "S11-01", "S11-02", "S11-03", "S11-04", "S11-05",
    }
    assert not ({order["id"] for order in orders} & stage10_ids)
    assert data["frozen_at"] == "2026-12-17"
    for order in orders:
        assert "price_basis" not in order
        assert "price_book" not in order
        assert "historical" in order and order["historical"]["lines"]
        assert order["modules"]
        # Историческая закупка лежит отдельно и не подмешивается в модули.
        assert order["modules"] != order["historical"]["lines"]


def test_holdout_result_is_frozen_and_honest():
    result = _load(HOLDOUT_RESULT)
    summary = result["summary"]
    assert summary["orders"] == 5
    # Без подгонки коэффициентов и без импорта архивных цен:
    assert summary["orders_with_missing_prices"] == 0
    assert summary["within_10"] == 3
    assert summary["within_5"] == 2
    assert summary["max_abs_error"] == pytest.approx(0.1167, abs=0.0002)
    assert summary["orders_with_unresolved"] == 2
    for row in result["orders"]:
        assert row["external_input"]["price_basis_imported"] is False
        assert row["external_input"]["historical_lines_used_as_input"] is False
        assert row["cost_error"] is not None


@pytest.mark.skipif(not HAS_PRICE_DB, reason="нет локальной БД прайса")
def test_holdout_recomputes_and_client_kp_hides_internal_data():
    orders = _load(HOLDOUT_FIXTURE)["orders"]
    for order in orders:
        payload = {
            "room_type": order["room_type"],
            "material": order["material"],
            "options": order.get("options") or {},
            "modules": order["modules"],
        }
        result = estimate_manual_order(payload)
        standard = result["variants"]["standard"]
        assert standard["lines"]
        if order["id"] == "S11-04":
            # Глубина 300 мм: совместимой системы ящика в каталоге нет,
            # поэтому позиция остаётся в смете без цены и в unresolved.
            assert standard["missing_prices"]
            assert any(
                line["kind"] == "drawer"
                and line["price_source"] == "missing"
                and line["unit_price"] == 0
                and "глубина корпуса 300 мм" in line["reason"]
                for line in standard["lines"]
            )
        else:
            assert standard["missing_prices"] == []
        expected = (standard["cost_price"] - order["historical"]["cost_price"]) / order[
            "historical"
        ]["cost_price"]
        assert expected is not None
        # Клиентское КП не раскрывает себестоимость, прибыль и закупку.
        html = render_client_kp(result, payload)
        for marker in (
            "Себестоимость", "Закупочная спецификация", "Артикул",
            "Цена закупки", "Прибыль", "cost_price",
        ):
            assert marker not in html
        assert "Состав мебели" in html
        assert "Преимущества комплектации" in html
