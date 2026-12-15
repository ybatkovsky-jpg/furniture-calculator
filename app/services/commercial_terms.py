"""Условия КП из настроек компании (не финансовая политика расчёта)."""

from __future__ import annotations

from app.config import settings


def conditions(validity_days: int | None = None) -> list[str]:
    validity = int(validity_days or settings.company_kp_validity_days)
    result = [
        (
            f"Срок изготовления — {settings.company_lead_time_days} "
            "рабочих дней с момента согласования"
        ),
        settings.company_payment_terms,
        f"Предложение действительно {validity} дней",
    ]
    included = []
    if settings.company_measurement_included:
        included.append("замер")
    if settings.company_delivery_included:
        included.append("доставка")
    if settings.company_installation_included:
        included.append("монтаж")
    if included:
        result.append(
            "Включено в стоимость: " + ", ".join(included)
        )
    result.append(
        f"Гарантия на корпусную мебель — "
        f"{settings.company_warranty_months} месяцев"
    )
    return result


__all__ = ["conditions"]
