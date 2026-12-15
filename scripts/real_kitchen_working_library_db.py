"""Инициализировать отдельную SQLAlchemy/Alembic-БД рабочей библиотеки."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_working_library_db import (
    library_database_url,
    load_library_db,
    seed_library_db,
)


def main() -> int:
    count = asyncio.run(seed_library_db())
    data = asyncio.run(load_library_db())
    print(json.dumps({
        "database": library_database_url(),
        "seeded": count,
        "constructions": len(data["constructions"]),
        "journal_entries": len(data["journal"]),
        "approval_status": {
            item["real_module_id"]: item["approval_status"]
            for item in data["constructions"]
        },
        "note": "Рабочая БД прайсов/политики не изменялась.",
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
