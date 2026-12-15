"""Экспортировать универсальный каталог конструктивных типов."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_type_catalog import build_type_catalog
from app.services.bazis_working_library import LIBRARY_DIR


def main() -> int:
    target = LIBRARY_DIR / "CONSTRUCTION_TYPE_CATALOG_2026-12-15.json"
    catalog = build_type_catalog()
    target.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({
        "file": str(target.relative_to(ROOT)),
        "types": {
            key: {
                "constructions": value["constructions"],
                "allowed_operations": value["allowed_operations"],
            }
            for key, value in catalog["types"].items()
        },
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
