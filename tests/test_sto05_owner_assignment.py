"""STO-05 legacy: назначение владельцев только по явному мэппингу и с аудитом."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Base
from app.models.web_quote import WebQuote, WebQuoteOwnerAudit
from scripts.assign_web_quote_owners import OwnerAssignmentError, assign_owners


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    path = tmp_path / "quotes.db"
    engine = create_engine(f"sqlite:///{path.as_posix()}", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                WebQuote(id="legacy-1", owner=None),
                WebQuote(id="legacy-2", owner=""),
                WebQuote(id="owned-1", owner="alice"),
            ]
        )
    return path


@pytest.fixture(autouse=True)
def _managers(monkeypatch):
    monkeypatch.setattr(
        settings,
        "web_managers",
        json.dumps({"alice": "token-a", "bob": "token-b"}),
    )
    monkeypatch.setattr(settings, "web_manager_token", "")


def _mapping(tmp_path: Path, rows: list[tuple[str, str, str]]) -> Path:
    path = tmp_path / "owners.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["quote_id", "owner", "reason"])
        writer.writerows(rows)
    return path


def test_dry_run_does_not_change_or_audit(db: Path, tmp_path: Path) -> None:
    mapping = _mapping(tmp_path, [("legacy-1", "bob", "перенос")])
    result = assign_owners(mapping, apply=False, changed_by="owner", database_path=db)
    assert result == {
        "applied": False,
        "planned": [{"quote_id": "legacy-1", "owner": "bob", "reason": "перенос"}],
    }
    engine = create_engine(f"sqlite:///{db.as_posix()}", future=True)
    with Session(engine) as session:
        assert session.get(WebQuote, "legacy-1").owner is None
        assert session.scalar(select(WebQuoteOwnerAudit)) is None


def test_apply_sets_owner_and_writes_audit(db: Path, tmp_path: Path) -> None:
    mapping = _mapping(tmp_path, [("legacy-1", "bob", "перенос")])
    result = assign_owners(mapping, apply=True, changed_by="owner", database_path=db)
    assert result["applied"] is True
    engine = create_engine(f"sqlite:///{db.as_posix()}", future=True)
    with Session(engine) as session:
        assert session.get(WebQuote, "legacy-1").owner == "bob"
        audit = session.scalar(select(WebQuoteOwnerAudit))
        assert audit.quote_id == "legacy-1"
        assert audit.old_owner is None
        assert audit.new_owner == "bob"
        assert audit.changed_by == "owner"
        assert audit.reason == "перенос"


def test_existing_owner_is_never_overwritten(db: Path, tmp_path: Path) -> None:
    mapping = _mapping(tmp_path, [("owned-1", "bob", "нельзя")])
    with pytest.raises(OwnerAssignmentError, match="уже имеет владельца"):
        assign_owners(mapping, apply=True, changed_by="owner", database_path=db)


def test_unknown_owner_is_rejected(db: Path, tmp_path: Path) -> None:
    mapping = _mapping(tmp_path, [("legacy-1", "charlie", "нельзя")])
    with pytest.raises(OwnerAssignmentError, match="отсутствует в WEB_MANAGERS"):
        assign_owners(mapping, apply=True, changed_by="owner", database_path=db)


def test_empty_manager_registry_rejects_assignment(db: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "web_managers", "")
    monkeypatch.setattr(settings, "web_manager_token", "")
    mapping = _mapping(tmp_path, [("legacy-1", "bob", "нельзя")])
    with pytest.raises(OwnerAssignmentError, match="Реестр"):
        assign_owners(mapping, apply=False, changed_by="owner", database_path=db)
