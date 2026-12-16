"""Проверки артефактов второго этапа sales-MVP.

Эталон и расчёт зафиксированы в docs/sales_rules; тест не требует
локального Excel и не обращается к БД.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = (
    ROOT / "docs" / "sales_rules"
    / "REFERENCE_KITCHEN_REAL_KITCHEN_02_2026-12-16.json"
)
EXPERIMENT = (
    ROOT / "docs" / "sales_rules"
    / "SALES_MVP_STAGE2_EXPERIMENT_2026-12-16.json"
)


def _reference():
    return json.loads(REFERENCE.read_text(encoding="utf-8"))


def _experiment():
    return json.loads(EXPERIMENT.read_text(encoding="utf-8"))


def test_reference_kitchen_has_explicit_fronts_not_hinge_division():
    data = _reference()
    modules = {row["id"]: row for row in data["modules"]}
    assert set(modules) == {"T1", "U1", "U2", "U3", "L1", "L2", "L3", "L4"}
    fronts = [front for row in modules.values() for front in row["fronts"]]
    assert len(fronts) == 14
    assert sum(1 for front in fronts if front["kind"] == "lift") == 1
    assert sum(1 for front in fronts if front["kind"] == "drawer") == 4
    assert sum(1 for front in fronts if front["kind"] == "hinged") == 9
    assert all(
        front["width_mm"] > 0 and front["height_mm"] > 0 for front in fronts
    )
    # Внешняя конфигурация — из PRO100/визуализации, а не деление петель.
    sources = " ".join(data["sources"]).lower()
    assert "pro100" in sources
    assert "визуализация" in sources
    assert modules["T1"]["evidence"]
    assert modules["L3"]["evidence"]


def test_three_fillings_have_full_priced_purchase():
    data = _experiment()
    variants = data["variants"]
    assert set(variants) == {"standard", "premium", "vip"}
    costs = []
    for key in ("standard", "premium", "vip"):
        variant = variants[key]
        assert variant["missing_prices"] == []
        assert variant["can_issue_kp"] is False
        assert variant["cost_price"] > 0
        costs.append(variant["cost_price"])
        lines = variant["lines"]
        assert all(line["quantity"] >= 0 for line in lines)
        assert all(line["price_source"] != "missing" for line in lines)
        assert any(line["kind"] == "lift" for line in lines)
        assert any(line["kind"] == "cutlery_tray" for line in lines)
        assert any(line["kind"] == "led" for line in lines)
        assert any(line["kind"] == "gola" for line in lines)
        # Ящик = один комплект, отдельной строки направляющих нет.
        assert not any("Направляющ" in line["name"] for line in lines)
        assert sum(
            1 for line in lines if line["kind"] == "drawer"
        ) == 1
        assert next(line for line in lines if line["kind"] == "drawer")["quantity"] == 4
    assert costs == sorted(costs)


def test_historical_split_and_reconciliation_are_documented():
    data = _experiment()
    history = data["historical"]
    assert history["available"] is True
    assert history["materials"] == 78400.0
    assert history["hardware"] == 45363.0
    assert history["self_cost"] == 123763.0
    assert history["materials"] + history["hardware"] == history["self_cost"]
    reconciliation = data["reconciliation"]
    keys = {row["group"] for row in reconciliation}
    assert "ldsp:томлесдрев" in keys
    assert "drawer" in keys
    assert "countertop" in keys
    # У каждого существенного расхождения есть причина.
    assert all(row["cause"] for row in reconciliation)


def test_handover_does_not_allow_vlm_mass_run():
    data = _experiment()
    assert data["timing"]["manual_input_seconds"] is None
    assert "не замерялось" in data["timing"]["manual_input_note"]
    assert any("proposal_only" in item for item in data["acceptance_limits"])
