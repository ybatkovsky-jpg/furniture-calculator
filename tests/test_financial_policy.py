"""Версии финансовой политики: утверждённая, историческая и подмена чисел."""

from __future__ import annotations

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
from app.services.pricing_policy import PricingPolicy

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
    assert record.coefficients["profit_rate"] == 0.35
    assert record.coefficients["noncash_markup"] == 1.10
    assert record.coefficients["installation_rate"] == 0.15
    assert policy_compliance_issues(policy) == []


def test_default_policy_version_comes_from_config() -> None:
    policy = PricingPolicy.from_config()
    assert policy.version == settings.policy_version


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
    policy = PricingPolicy(version="1.0", profit_rate=0.30)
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
    changed = policy_fingerprint(PricingPolicy(profit_rate=0.30))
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
