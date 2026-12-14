"""FIN-08/FIN-09: единая политика из БД и совместимость фурнитуры."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.models.settings import CalcSettings
from app.services.completeness import check_modules
from app.services.kp_variants import build_variants
from app.services.pricing_policy import PricingPolicy, load_default_policy_sync
from app.web import server


def _policy(profit_rate: float) -> PricingPolicy:
    return PricingPolicy(profit_rate=profit_rate)


def test_build_variants_uses_passed_policy() -> None:
    """FIN-08: варианты КП считаются той же политикой, а не config."""
    from tests.test_kp_variants import MODULES, catalog

    cheap = build_variants(MODULES, catalog=catalog(), policy=_policy(0.30))
    dear = build_variants(MODULES, catalog=catalog(), policy=_policy(0.40))
    assert cheap and dear
    assert dear[0].final_cash > cheap[0].final_cash


def test_web_order_uses_db_policy(monkeypatch) -> None:
    payload = {
        "products": [
            {"id": "P1", "name": "Тумба", "material": 1000, "edge": 100,
             "facade": 1000, "hardware": 500},
        ],
        "trips": 1,
    }
    monkeypatch.setattr(server, "load_default_policy_sync", lambda: _policy(0.30))
    cheap = server._calculate_web_order(payload).final_cash
    monkeypatch.setattr(server, "load_default_policy_sync", lambda: _policy(0.45))
    dear = server._calculate_web_order(payload).final_cash
    assert dear > cheap


def test_sync_policy_reads_calc_settings(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "policy.db"
    engine = create_engine(f"sqlite:///{db.as_posix()}", future=True)
    CalcSettings.__table__.create(engine)
    with Session(engine) as session, session.begin():
        session.add(
            CalcSettings(
                name="Тестовая политика", is_default=1, is_active=1,
                profit_rate=0.35, manufacturing_rate=0.80,
            )
        )
    monkeypatch.setattr(settings, "database_url", f"sqlite+aiosqlite:///{db.as_posix()}")
    policy = load_default_policy_sync()
    assert policy.profit_rate == 0.35
    assert policy.manufacturing_rate == 0.80


def test_drawer_width_over_series_blocks() -> None:
    """FIN-09: ящик шире паспортной серии — блокировка."""
    result = check_modules(
        [{
            "type": "lower_base", "width": 1200, "height": 820, "depth": 560,
            "drawers": {"count": 1},
        }],
        {
            "drawers": {"max_width_mm": 900, "max_load_kg": 30, "load_kg": 10},
            "handles": {"price": 1},
        },
    )
    assert result["ok"] is False
    assert any(issue["code"] == "drawer_width_over_series" for issue in result["issues"])


def test_insufficient_hinges_blocks() -> None:
    """FIN-09: петель меньше нормы по высоте фасада — блокировка."""
    result = check_modules(
        [{
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "facades": {"count": 2},
        }],
        {
            "hinges": {"price": 1},
            "handles": {"price": 1},
            "hinge_count": 1,
        },
    )
    assert result["ok"] is False
    assert any(issue["code"] == "hinges_insufficient" for issue in result["issues"])


def test_drawer_series_without_passport_is_not_silent() -> None:
    result = check_modules(
        [{
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "drawers": {"count": 1},
        }],
        {"drawers": {"price": 1}, "handles": {"price": 1}},
    )
    assert any(
        issue["code"] == "drawer_series_data_missing" for issue in result["issues"]
    )
    issue = next(
        issue for issue in result["issues"]
        if issue["code"] == "drawer_series_data_missing"
    )
    assert issue["severity"] == "needs_confirmation"


def test_calculated_hinge_count_is_not_confirmed() -> None:
    """Расчётное количество петель не считается подтверждённым."""
    result = check_modules(
        [{
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "facades": {"count": 2},
        }],
        {"hinges": {"price": 1}, "handles": {"price": 1}},
    )
    codes = {issue["code"] for issue in result["issues"]}
    assert "hinge_count_unconfirmed" in codes
    assert result["ok"] is True  # это подтверждение, а не блокировка


def test_compatibility_is_per_module_not_order_total() -> None:
    """У каждого модуля свой артикул/количество, а не общий итог заказа."""
    modules = [
        {
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "facades": {"count": 2}, "hinge_count": 1, "hinge_article": "H-A",
        },
        {
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "facades": {"count": 2}, "hinge_count": 4, "hinge_article": "H-B",
        },
    ]
    result = check_modules(
        modules,
        {"hinges": {"price": 1, "brand": "FIRMAX"}, "handles": {"price": 1}},
    )
    blocking = [
        issue for issue in result["issues"]
        if issue["severity"] == "blocking"
    ]
    assert [issue["module_index"] for issue in blocking] == [0]
    assert blocking[0]["code"] == "hinges_insufficient"


def test_drawer_compatibility_uses_module_series() -> None:
    modules = [
        {
            "type": "lower_base", "width": 1200, "height": 820, "depth": 560,
            "drawers": {"count": 1},
            "hardware": {
                "drawers": {
                    "max_width_mm": 900, "max_load_kg": 30, "load_kg": 10,
                    "article": "BOX-900",
                }
            },
        },
        {
            "type": "lower_base", "width": 600, "height": 820, "depth": 560,
            "drawers": {"count": 1},
            "hardware": {
                "drawers": {
                    "max_width_mm": 900, "max_load_kg": 30, "load_kg": 10,
                    "article": "BOX-900",
                }
            },
        },
    ]
    result = check_modules(
        modules,
        {"drawers": {"price": 1}, "handles": {"price": 1}},
    )
    blocking = [
        issue for issue in result["issues"]
        if issue["severity"] == "blocking"
    ]
    assert [issue["module_index"] for issue in blocking] == [0]
    assert blocking[0]["code"] == "drawer_width_over_series"
