"""Версионированная финансовая политика (production readiness, P0).

Раньше коэффициенты были набором чисел в `config.py`/`CalcSettings`, а версия
`"1.0"` — просто строкой. Изменить `PROFIT_RATE` в `.env` можно было, не меняя
версию, и смета «утверждённой политики» тихо считалась по другим числам.

Здесь зафиксирован реестр версий:

* `1.0` — рабочая политика с 13.12.2026: 30 % прибыли, 35 % — альтернативный сценарий;
  ×1,10 безнал, монтаж 15 % от цены клиента;
* `0.9` — историческая (30 % / ×1,13 / монтаж 0,55) — только для регрессии,
  в production не выпускает КП;
* любая неизвестная версия или несовпадение коэффициентов с записью —
  блокируют КП (fail closed), а не «подставляют похожие числа».

Коэффициенты в этом модуле НЕ меняются без решения собственника: реестр —
сверка, а не новый источник чисел.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PRODUCTION_VERSION = "1.0"

# Коэффициенты, которые обязаны совпадать с утверждённой записью.
CORE_COEFFICIENTS = (
    "manufacturing_rate",
    "installation_rate",
    "design_rate",
    "overhead_rate",
    "profit_rate",
    "tech_director_rate",
    "manager_rate",
    "designer_rate",
    "noncash_markup",
    "min_margin_rate",
    "max_discount_percent",
    "sheet_reserve_rate",
)


@dataclass(frozen=True)
class PolicyRecord:
    """Утверждённая версия политики."""

    version: str
    status: str
    approved_at: str
    approved_by: str
    coefficients: Mapping[str, float]
    note: str = ""

    @property
    def is_production_ready(self) -> bool:
        return self.status == "approved"


POLICIES: dict[str, PolicyRecord] = {
    "1.0": PolicyRecord(
        version="1.0",
        status="approved",
        approved_at="2026-11-24",
        approved_by="собственник",
        coefficients={
            "manufacturing_rate": 0.80,
            "installation_rate": 0.15,
            "design_rate": 0.10,
            "overhead_rate": 0.05,
            "profit_rate": 0.30,
            "tech_director_rate": 0.015,
            "manager_rate": 0.0,
            "designer_rate": 0.0,
            "noncash_markup": 1.10,
            "min_margin_rate": 0.15,
            "max_discount_percent": 10.0,
            "sheet_reserve_rate": 0.30,
        },
        note=(
            "Рабочая ставка 30 % (решение 13.12.2026), 35 % — альтернативный сценарий; ×1,10 / монтаж 15 % "
            "от конечной цены клиента."
        ),
    ),
    "0.9": PolicyRecord(
        version="0.9",
        status="historical",
        approved_at="2025-01-01",
        approved_by="архив",
        coefficients={
            "manufacturing_rate": 0.80,
            "installation_rate": 0.55,
            "design_rate": 0.10,
            "overhead_rate": 0.05,
            "profit_rate": 0.30,
            "tech_director_rate": 0.015,
            "manager_rate": 0.0,
            "designer_rate": 0.0,
            "noncash_markup": 1.13,
            "min_margin_rate": 0.15,
            "max_discount_percent": 10.0,
            "sheet_reserve_rate": 0.30,
        },
        note=(
            "Исторический режим (30 % / ×1,13 / монтаж 0,55). Только для "
            "регрессии: КП по нему не выпускается."
        ),
    ),
}


def get_policy(version: str) -> PolicyRecord | None:
    return POLICIES.get(str(version or "").strip())


def current_policy() -> PolicyRecord:
    return POLICIES[PRODUCTION_VERSION]


def policy_fingerprint(policy: Any) -> str:
    """Стабильный хэш коэффициентов политики (для снимка сметы)."""
    data = {
        name: getattr(policy, name, None)
        for name in CORE_COEFFICIENTS
    }
    data["version"] = str(getattr(policy, "version", "") or "")
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def policy_compliance_issues(policy: Any) -> list[str]:
    """Список причин, по которым политику нельзя применять в production.

    Пустой список — политика совпадает с утверждённой записью.
    """
    issues: list[str] = []
    version = str(getattr(policy, "version", "") or "")
    record = get_policy(version)
    if record is None:
        return [
            (
                f"Неизвестная версия финансовой политики «{version or 'пусто'}»: "
                "утверждение и выпуск КП запрещены"
            )
        ]
    if not record.is_production_ready:
        issues.append(
            f"Версия политики {version} имеет статус «{record.status}» "
            "(не утверждена для production)"
        )
        return issues

    mismatches: list[str] = []
    for name in CORE_COEFFICIENTS:
        actual = getattr(policy, name, None)
        expected = record.coefficients.get(name)
        if actual is None or expected is None:
            continue
        try:
            if abs(float(actual) - float(expected)) > 1e-9:
                mismatches.append(f"{name}: {actual} вместо {expected}")
        except (TypeError, ValueError):
            mismatches.append(f"{name}: нечисловое значение")
    if mismatches:
        issues.append(
            f"Коэффициенты не совпадают с утверждённой версией {version}: "
            + "; ".join(mismatches)
            + ". Изменение коэффициентов требует новой версии и решения "
            "собственника."
        )
    return issues
