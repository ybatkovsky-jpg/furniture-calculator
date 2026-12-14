"""Версии финансовой политики: утверждённая, историческая и подмена чисел."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.config import settings
from app.services.calc_engine import calculate_full_cost
from app.services.financial_policy import (
    PRODUCTION_VERSION,
    current_policy,
    get_policy,
    policy_compliance_issues,
    policy_fingerprint,
)
from app.services.pricing_policy import PricingPolicy, load_policy_from_sqlite

MODULE = {
    "type": "lower_base", "width": 600, "depth": 560, "height": 820,
    "quantity": 1, "facades": {"count": 1}, "shelves": 1,
}
MATERIALS = {
    "ldsp": {"price": 6000, "price_unit": "лист"},
    "facades": {"name": "ПВХ", "price": 5000, "price_unit": "м²"},
    "edge": {"price": 34, "thickness_mm": 0.8},
}
HARDWARE = {"hinges": {"price": 200}, "handles": {"price": 550}}
PRICE_BOOK = {"hdf": 1000, "confirmat": 2, "adjustable_feet": 50, "plinth": 1500}


def test_current_policy_is_approved_and_matches_owner_decision() -> None:
    policy = PricingPolicy.from_config()
    record = current_policy()

    assert record.version == PRODUCTION_VERSION
    assert record.status == "approved"
    assert policy.version == PRODUCTION_VERSION
    assert record.coefficients["profit_rate"] == 0.30
    assert record.coefficients["noncash_markup"] == 1.10
    assert record.coefficients["installation_rate"] == 0.15
    assert policy_compliance_issues(policy) == []


def test_default_policy_version_comes_from_config() -> None:
    policy = PricingPolicy.from_config()
    assert policy.version == settings.policy_version


def test_env_example_matches_approved_registry() -> None:
    """FIN-06: чистый .env из примера проходит сверку с политикой 1.0."""
    example = Path(__file__).resolve().parents[1] / ".env.example"
    values: dict[str, str] = {}
    for line in example.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()

    policy = PricingPolicy(
        manufacturing_rate=float(values["MANUFACTURING_RATE"]),
        installation_rate=float(values["INSTALLATION_RATE"]),
        design_rate=float(values["DESIGN_RATE"]),
        overhead_rate=float(values["OVERHEAD_RATE"]),
        profit_rate=float(values["PROFIT_RATE"]),
        tech_director_rate=float(values["TECH_DIRECTOR_RATE"]),
        manager_rate=float(values["MANAGER_RATE"]),
        designer_rate=float(values["DESIGNER_RATE"]),
        noncash_markup=float(values["NONCASH_MARKUP"]),
        min_margin_rate=float(values["MIN_MARGIN_RATE"]),
        max_discount_percent=float(values["MAX_DISCOUNT_PERCENT"]),
        sheet_reserve_rate=float(values["SHEET_RESERVE_RATE"]),
        version=values.get("POLICY_VERSION", PRODUCTION_VERSION),
        policy_status="approved",
    )
    assert policy_compliance_issues(policy) == []
    record = current_policy()
    for name in (
        "manufacturing_rate", "installation_rate", "design_rate",
        "overhead_rate", "profit_rate", "tech_director_rate",
        "manager_rate", "designer_rate", "noncash_markup",
        "min_margin_rate", "max_discount_percent", "sheet_reserve_rate",
    ):
        assert getattr(policy, name) == record.coefficients[name]


def test_historical_policy_is_not_production_ready() -> None:
    record = get_policy("0.9")
    assert record is not None
    assert record.status == "historical"

    policy = PricingPolicy(version="0.9", profit_rate=0.30, noncash_markup=1.13)
    issues = policy_compliance_issues(policy)
    assert issues and "historical" in issues[0]

    result = calculate_full_cost(
        [MODULE], MATERIALS, HARDWARE, [], zone_type="Кухня",
        price_book=PRICE_BOOK, settings=policy,
    )
    assert result.can_issue_kp is False


def test_unknown_policy_version_blocks_kp() -> None:
    policy = PricingPolicy(version="42.0")
    result = calculate_full_cost(
        [MODULE], MATERIALS, HARDWARE, [], zone_type="Кухня",
        price_book=PRICE_BOOK, settings=policy,
    )

    assert result.can_issue_kp is False
    assert any("Неизвестная версия" in warning for warning in result.warnings)


def test_changed_coefficient_without_new_version_blocks_kp() -> None:
    """Главный риск: поменяли PROFIT_RATE, версия осталась «1.0»."""
    policy = PricingPolicy(version="1.0", profit_rate=0.25)
    issues = policy_compliance_issues(policy)
    assert any("profit_rate" in issue for issue in issues)

    result = calculate_full_cost(
        [MODULE], MATERIALS, HARDWARE, [], zone_type="Кухня",
        price_book=PRICE_BOOK, settings=policy,
    )
    assert result.can_issue_kp is False
    assert any("новой версии" in warning for warning in result.warnings)


def test_risk_reserve_is_not_core_and_does_not_block() -> None:
    policy = PricingPolicy(version="1.0", risk_reserve_rate=0.05)
    assert policy_compliance_issues(policy) == []


def test_fingerprint_changes_with_coefficients() -> None:
    base = policy_fingerprint(PricingPolicy())
    changed = policy_fingerprint(PricingPolicy(profit_rate=0.25))
    assert base != changed
    assert base == policy_fingerprint(PricingPolicy())


def test_calc_settings_cannot_silently_override_core() -> None:
    policy = PricingPolicy.from_calc_settings(
        type("Row", (), {"profit_rate": 0.10, "version": "1.0"})()
    )
    assert policy.profit_rate == 0.10
    assert policy_compliance_issues(policy)


@pytest.mark.parametrize("version", ["", "1.0.0", "approved"])
def test_versions_are_exact(version: str) -> None:
    assert get_policy(version) is None


def test_policy_is_read_from_database_file(tmp_path: Path) -> None:
    """Финансовая политика берётся из БД (только чтение), а не из .env."""
    path = tmp_path / "price.db"
    connection = sqlite3.connect(path)
    connection.execute(
        "create table calc_settings (id integer primary key, is_active int, "
        "is_default int, profit_rate real, version text, policy_status text)"
    )
    connection.execute(
        "insert into calc_settings (is_active, is_default, profit_rate, version, "
        "policy_status) values (1, 1, 0.30, '1.0', 'approved')"
    )
    connection.commit()
    connection.close()

    policy = load_policy_from_sqlite(path)
    assert policy.source == "db"
    assert policy.profit_rate == 0.30
    assert policy.version == "1.0"
    assert policy_compliance_issues(policy) == []


def test_missing_database_policy_falls_back_to_config(tmp_path: Path) -> None:
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    policy = load_policy_from_sqlite(path)
    assert policy.source == "config"
    assert policy.profit_rate == 0.30
