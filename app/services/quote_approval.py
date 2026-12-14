"""Утверждение сметы и выпуск КП по утверждённому снимку (P0).

Правила, которые здесь зафиксированы:

1. Утвердить можно только смету, прошедшую каноническую проверку
   (`app.domain.estimate.build_estimate`): у каждой строки есть цена и
   источник, сумма строк равна итогу, политика утверждена.
2. Вместе с утверждением сохраняются ВАРИАНТЫ КП (Standard/Premium/VIP),
   опции и скидка. КП больше не пересчитывается по живому прайсу: иначе
   утверждённая цена и цена в PDF/DOCX могли разойтись.
3. Любое изменение состава (пересчёт) удаляет утверждение. КП запрашивается
   только с теми опциями и скидкой, которые были утверждены; иначе — отказ.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from app.domain.estimate import Estimate, build_estimate
from app.services.kp_variants import Variant, build_variants


class ApprovalError(Exception):
    """Отказ в утверждении/выпуске КП. `status_code` — для HTTP-слоя."""

    def __init__(self, message: str, *, status_code: int = 409, details: list[str] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.details = details or []

    def as_dict(self) -> dict[str, Any]:
        return {"detail": self.message, "reasons": self.details}


DEFAULT_OPTIONS = {"gola": False, "led": False, "accessories": False}


def normalize_options(raw: Any) -> dict[str, bool]:
    """Только известные опции, только bool. Неизвестный ключ — ошибка ввода."""
    if raw is None:
        return dict(DEFAULT_OPTIONS)
    if not isinstance(raw, dict):
        raise ApprovalError("Опции должны быть объектом", status_code=400)
    unknown = set(raw) - set(DEFAULT_OPTIONS)
    if unknown:
        raise ApprovalError(
            f"Неизвестные опции: {', '.join(sorted(unknown))}", status_code=400
        )
    return {key: bool(raw.get(key, False)) for key in DEFAULT_OPTIONS}


def normalize_discount(value: Any, max_discount_percent: float) -> float:
    """Скидка 0..потолок политики. Отрицательная/NaN — отказ, не «наценка»."""
    try:
        discount = float(value or 0)
    except (TypeError, ValueError) as exc:
        raise ApprovalError("Скидка должна быть числом", status_code=400) from exc
    if not math.isfinite(discount) or discount < 0:
        raise ApprovalError("Скидка не может быть отрицательной", status_code=400)
    if discount > float(max_discount_percent):
        raise ApprovalError(
            f"Скидка {discount:g}% выше согласованного потолка "
            f"{float(max_discount_percent):g}%: нужно решение собственника",
            status_code=400,
        )
    return round(discount, 2)


def _max_discount(quote: dict[str, Any]) -> float:
    policy = quote.get("policy") or {}
    try:
        return float(policy.get("max_discount_percent") or 10.0)
    except (TypeError, ValueError):
        return 10.0


def approved_estimate(data: dict[str, Any], quote_id: str) -> Estimate:
    """Каноническая смета текущего снимка (без права утверждения)."""
    quote = data.get("quote") or {}
    return build_estimate(quote, quote_id=str(quote_id))


def build_approval(
    data: dict[str, Any],
    quote_id: str,
    *,
    approved_by: str,
    options: Any = None,
    discount: Any = 0,
    catalog: dict[str, list[dict]] | None = None,
    price_book: dict[str, float] | None = None,
    policy: Any | None = None,
) -> dict[str, Any]:
    """Проверить смету и зафиксировать утверждение вместе с вариантами КП."""
    modules = data.get("modules") or []
    if not modules:
        raise ApprovalError("Состав пустой — утверждать нечего", status_code=400)

    estimate = approved_estimate(data, quote_id)
    if not estimate.can_approve:
        raise ApprovalError(
            "Смета не готова к утверждению",
            details=[issue.message for issue in estimate.blocking_issues],
        )

    normalized_options = normalize_options(options)
    normalized_discount = normalize_discount(
        discount, _max_discount(data.get("quote") or {})
    )

    variants = build_variants(
        modules,
        zone_type=data.get("zone"),
        options=normalized_options,
        discount_percent=normalized_discount,
        catalog=catalog,
        price_book=price_book,
        policy=policy,
    )
    if not variants:
        raise ApprovalError(
            "Не удалось собрать ни одного варианта КП: проверьте материалы прайса"
        )
    for variant in variants:
        if variant.final_cash <= 0:
            raise ApprovalError(
                f"Вариант «{variant.name}» имеет нулевую цену — утверждение запрещено"
            )

    return {
        "approved_by": approved_by,
        "approved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "quote_hash": estimate.content_hash(),
        "policy_version": estimate.policy_version,
        "price_catalog_version": estimate.price_catalog_version,
        "options": normalized_options,
        "discount_percent": normalized_discount,
        "variants": [variant.as_dict() for variant in variants],
        "estimate": estimate.as_dict(),
    }


def approved_variants(
    data: dict[str, Any],
    quote_id: str,
    *,
    names: list[str] | None = None,
    options: Any = None,
    discount: Any = 0,
) -> list[Variant]:
    """Варианты из утверждённого снимка; отказ, если смета изменилась."""
    quote = data.get("quote") or {}
    approval = quote.get("approval") or {}
    if not approval:
        raise ApprovalError(
            "Сначала подтвердите состав: без утверждения КП не выпускается"
        )
    stored = approval.get("variants") or []
    if not stored:
        raise ApprovalError(
            "В утверждении нет зафиксированных вариантов КП — подтвердите состав заново"
        )

    estimate = approved_estimate(data, quote_id)
    if not estimate.can_approve:
        raise ApprovalError(
            "Утверждённая смета больше не проходит проверку",
            details=[issue.message for issue in estimate.blocking_issues],
        )
    if approval.get("quote_hash") and approval["quote_hash"] != estimate.content_hash():
        raise ApprovalError(
            "Смета изменилась после утверждения — подтвердите состав заново"
        )

    normalized_options = normalize_options(approval.get("options") or options)
    approved_discount = float(approval.get("discount_percent") or 0)
    requested_discount = normalize_discount(discount, _max_discount(quote))
    if requested_discount and abs(requested_discount - approved_discount) > 1e-9:
        raise ApprovalError(
            "Скидка отличается от утверждённой: "
            f"{requested_discount:g}% против {approved_discount:g}%. "
            "Измените смету и подтвердите заново",
            status_code=409,
        )
    if options:
        requested_options = normalize_options(options)
        if requested_options != normalized_options:
            raise ApprovalError(
                "Опции отличаются от утверждённых — подтвердите состав заново"
            )

    variants = [Variant.from_dict(row) for row in stored]
    if names:
        wanted = {str(name) for name in names}
        variants = [variant for variant in variants if variant.name in wanted]
    if not variants:
        raise ApprovalError("Не выбран ни один утверждённый вариант КП", status_code=400)
    return variants
