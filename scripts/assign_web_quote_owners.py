"""STO-05 legacy: безопасное назначение владельцев старым web_quotes.

Правила:
* по умолчанию — только план (dry-run), запись требует `--apply`;
* назначается только расчёт без владельца (NULL/пусто); чужой owner не
  перезаписывается;
* новый owner обязан быть в реестре WEB_MANAGERS/WEB_MANAGER_TOKEN;
* каждая запись попадает в `web_quote_owner_audit` (кто, когда, почему).

Пример:
    python scripts/assign_web_quote_owners.py \\
        --mapping scripts/owners_example.csv --changed-by owner --apply
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.db.urls import sync_database_url
from app.models.web_quote import WebQuote, WebQuoteOwnerAudit


class OwnerAssignmentError(RuntimeError):
    """Назначение владельца отклонено; изменения не применены."""


def _known_owners() -> set[str]:
    owners = set(settings.manager_tokens)
    if not owners:
        raise OwnerAssignmentError(
            "Реестр WEB_MANAGERS/WEB_MANAGER_TOKEN пуст: назначать владельца некому"
        )
    return owners


def load_mapping(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"quote_id", "owner", "reason"}
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise OwnerAssignmentError(
                f"В {path} нужны колонки quote_id, owner, reason"
            )
        for line_no, row in enumerate(reader, start=2):
            quote_id = str(row.get("quote_id") or "").strip()
            owner = str(row.get("owner") or "").strip()
            reason = str(row.get("reason") or "").strip()
            if not quote_id or not owner or not reason:
                raise OwnerAssignmentError(
                    f"{path}:{line_no}: quote_id, owner и reason обязательны"
                )
            if quote_id in seen:
                raise OwnerAssignmentError(
                    f"{path}:{line_no}: дубль quote_id {quote_id}"
                )
            seen.add(quote_id)
            rows.append({"quote_id": quote_id, "owner": owner, "reason": reason})
    return rows


def assign_owners(
    mapping_path: Path,
    *,
    apply: bool,
    changed_by: str,
    database_path: Path | None = None,
) -> dict[str, Any]:
    changed_by = str(changed_by or "").strip()
    if not changed_by:
        raise OwnerAssignmentError("Нужен --changed-by: кто назначает владельца")
    known = _known_owners()
    rows = load_mapping(mapping_path)
    url = (
        f"sqlite:///{Path(database_path).as_posix()}"
        if database_path is not None
        else sync_database_url(settings.database_url)
    )
    engine = create_engine(url, future=True)
    planned: list[dict[str, str]] = []
    errors: list[str] = []
    with Session(engine) as session:
        for row in rows:
            quote = session.get(WebQuote, row["quote_id"])
            if quote is None:
                errors.append(f"{row['quote_id']}: расчёт не найден")
                continue
            if str(quote.owner or "").strip():
                errors.append(
                    f"{row['quote_id']}: уже имеет владельца — перезапись запрещена"
                )
                continue
            if row["owner"] not in known:
                errors.append(
                    f"{row['quote_id']}: owner {row['owner']!r} отсутствует в WEB_MANAGERS"
                )
                continue
            planned.append(row)
        if errors:
            raise OwnerAssignmentError("; ".join(errors))
        if not apply:
            return {"applied": False, "planned": planned}

        for row in planned:
            quote = session.get(WebQuote, row["quote_id"])
            if quote is None or str(quote.owner or "").strip():
                raise OwnerAssignmentError(
                    f"{row['quote_id']}: расчёт изменился во время назначения"
                )
            old_owner = quote.owner
            quote.owner = row["owner"]
            session.add(
                WebQuoteOwnerAudit(
                    quote_id=row["quote_id"],
                    old_owner=old_owner,
                    new_owner=row["owner"],
                    changed_by=changed_by,
                    reason=row["reason"],
                )
            )
        session.commit()
    return {"applied": True, "planned": planned}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping", required=True, type=Path)
    parser.add_argument("--changed-by", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = assign_owners(
            args.mapping, apply=args.apply, changed_by=args.changed_by
        )
    except OwnerAssignmentError as exc:
        print(f"ОТКАЗ: {exc}")
        return 1
    mode = "ПРИМЕНЕНО" if result["applied"] else "ПЛАН (dry-run)"
    for row in result["planned"]:
        print(f"{mode}: {row['quote_id']} -> {row['owner']} ({row['reason']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
