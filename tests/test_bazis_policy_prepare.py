"""Политика 1.0 в calc_settings на копии БД и блокировка без неё в prod."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from app.services.bazis_tier_estimate import tier_estimate
from app.services.pricing_policy import load_policy_from_sqlite
from scripts.bazis_policy_prepare import prepare_policy_copy
from tests.test_bazis_tier_estimate import catalog, spec


def _calc_db(path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "create table calc_settings ("
        "id integer primary key, name varchar(100) not null, description varchar(255), "
        "manufacturing_rate real, installation_rate real, design_rate real, "
        "overhead_rate real, profit_rate real, tech_director_rate real, "
        "manager_rate real, designer_rate real, measurement_fee real, "
        "delivery_fee real, delivery_fee_client real, noncash_markup real, "
        "sheet_utilization real, designer_bonus_rate real, is_default integer, "
        "is_active integer, created_at datetime, updated_at datetime)"
    )
    connection.commit()
    connection.close()


def test_policy_copy_is_filled_and_working_db_untouched(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "copy.db"
    _calc_db(source)
    result = prepare_policy_copy(source, target)
    assert result["source"] == "db"
    assert result["policy_version"] == "1.0"
    assert result["profit_rate"] == 0.30
    assert result["installation_rate"] == 0.15
    assert result["noncash_markup"] == 1.10
    assert result["compliance_issues"] == []

    connection = sqlite3.connect(source)
    assert connection.execute("select count(*) from calc_settings").fetchone()[0] == 0
    connection.close()
    loaded = load_policy_from_sqlite(target)
    assert loaded.source == "db"
    assert loaded.profit_rate == 0.30


def test_production_without_active_policy_blocks_approval(tmp_path, monkeypatch):
    empty = tmp_path / "empty.db"
    _calc_db(empty)
    monkeypatch.setattr(
        "app.services.bazis_tier_estimate.settings",
        SimpleNamespace(is_production=True),
    )
    row = tier_estimate(
        spec(), tier_key="base", catalog=catalog(), db_path=empty,
        hardware_counts={"hinges": 2, "handles": 1},
    )
    assert row["policy"]["source"] == "config"
    assert row["policy"]["status"] == "unverified"
    assert any(
        "производственном режиме" in issue
        for issue in row["policy"]["compliance_issues"]
    )
    assert row["client_price"]["available"] is False
    assert row["estimate"].can_approve is False


def test_production_with_prepared_policy_reads_db(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    target = tmp_path / "copy.db"
    _calc_db(source)
    prepare_policy_copy(source, target)
    monkeypatch.setattr(
        "app.services.bazis_tier_estimate.settings",
        SimpleNamespace(is_production=True),
    )
    row = tier_estimate(
        spec(), tier_key="base", catalog=catalog(), db_path=target,
        hardware_counts={"hinges": 2, "handles": 1},
    )
    assert row["policy"]["source"] == "db"
    assert row["policy"]["profit_rate"] == 0.30
    assert row["policy"]["compliance_issues"] == []
