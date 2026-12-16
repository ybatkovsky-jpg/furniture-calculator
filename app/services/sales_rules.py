"""Загрузка извлечённых правил продажного MVP.

Правила лежат в docs/sales_rules/*.json и не требуют БД или сети.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RULES_PATH = ROOT / "docs" / "sales_rules" / "TECHNOLOGY_RULES_2026-12-16.json"
CATALOG_PATH = ROOT / "docs" / "sales_rules" / "PRICE_HARDWARE_SYSTEMS_2026-12-16.json"


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_sales_rules(path: str | None = None) -> dict[str, Any]:
    target = Path(path) if path else RULES_PATH
    return _read(target)


@lru_cache(maxsize=1)
def load_hardware_catalog(path: str | None = None) -> dict[str, Any]:
    target = Path(path) if path else CATALOG_PATH
    return _read(target)


def company_filling_defaults() -> dict[str, Any]:
    rules = load_sales_rules()
    shelf_defaults = rules.get("shelf_defaults") or {}
    return {
        "hinge_policy": rules.get("hinge_policy"),
        "shelf_defaults": {
            key: value
            for key, value in shelf_defaults.items()
            if isinstance(value, int)
        },
        "rules_version": rules.get("schema_version"),
    }


__all__ = [
    "company_filling_defaults",
    "load_hardware_catalog",
    "load_sales_rules",
]
