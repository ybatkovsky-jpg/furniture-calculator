"""Комплектность и совместимость: обязательные элементы по типу мебели.

Правила не дают молча потерять петли, ручки, ящики или заднюю стенку.
Неизвестное помечается `assumption`/`needs_confirmation`, а не считается
нормой. Техническая совместимость (LED/БП, петли, ящики) — в
`app.services.compatibility`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services.compatibility import (
    LedSpec,
    check_drawers,
    check_hinges,
    check_led,
)
from app.services.hardware_calc import hinges_per_door

KNOWN_TYPES = {
    "lower_base",
    "upper_base",
    "penal",
    "wardrobe",
    "table",
    "counter",
    "shelf_unit",
    "corner",
    "column",
}
SLIDING = {"sliding", "sliding_doors"}
NO_HANDLE_MODES = {"gola", "push", "lift", "push_to_open"}


@dataclass(frozen=True)
class CompletenessIssue:
    code: str
    severity: str  # blocking | warning | assumption | needs_confirmation
    message: str
    module_index: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "module_index": self.module_index,
        }


def check_modules(
    modules: list[dict[str, Any]],
    hardware: dict[str, Any] | None = None,
    *,
    led: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Проверить обязательные элементы и совместимость."""
    hardware = hardware or {}
    issues: list[CompletenessIssue] = []
    hinges_selected = bool(hardware.get("hinges"))
    handles_selected = bool(hardware.get("handles"))
    drawers_selected = bool(hardware.get("drawers"))

    for index, module in enumerate(modules):
        module_type = str(module.get("type") or "")
        width = float(module.get("width") or module.get("width_mm") or 0)
        height = float(module.get("height") or module.get("height_mm") or 0)
        depth = float(module.get("depth") or module.get("depth_mm") or 0)
        if module_type not in KNOWN_TYPES:
            issues.append(
                CompletenessIssue(
                    "unknown_type",
                    "blocking",
                    f"неизвестный тип модуля «{module_type}»",
                    index,
                )
            )
        if width <= 0 or height <= 0 or depth < 0:
            issues.append(
                CompletenessIssue(
                    "invalid_dimensions",
                    "blocking",
                    "габариты модуля не заданы или отрицательны",
                    index,
                )
            )

        facades = module.get("facades") or {}
        if isinstance(facades, dict):
            doors = int(facades.get("count") or 0)
        elif isinstance(facades, list):
            doors = len(facades)
        else:
            doors = 0
        door_system = str(module.get("door_system") or "").lower()
        handle_mode = str(
            module.get("handle_mode") or hardware.get("handle_mode") or ""
        ).lower()
        drawers_raw = module.get("drawers") or {}
        if isinstance(drawers_raw, dict):
            drawers = int(drawers_raw.get("count") or 0)
        elif isinstance(drawers_raw, list):
            drawers = len(drawers_raw)
        else:
            drawers = 0

        if doors > 0:
            if door_system not in SLIDING and not hinges_selected:
                issues.append(
                    CompletenessIssue(
                        "hinges_missing",
                        "blocking",
                        "есть двери, но петли не выбраны",
                        index,
                    )
                )
            if handle_mode not in NO_HANDLE_MODES and not handles_selected:
                issues.append(
                    CompletenessIssue(
                        "handles_missing",
                        "blocking",
                        "есть фасады, но ручки не выбраны",
                        index,
                    )
                )
        elif module_type in {"lower_base", "upper_base", "shelf_unit"}:
            issues.append(
                CompletenessIssue(
                    "open_niche_assumed",
                    "assumption",
                    "модуль без фасадов — открытая ниша/полки, требуется подтверждение",
                    index,
                )
            )

        if drawers > 0 and not drawers_selected:
            issues.append(
                CompletenessIssue(
                    "drawers_missing",
                    "blocking",
                    "есть ящики, но система ящиков не выбрана",
                    index,
                )
            )

        # Задняя стенка не является полем модуля: честно помечаем как
        # предположение, а не молча считаем, что её нет.
        if module_type in {"wardrobe", "penal", "lower_base"}:
            issues.append(
                CompletenessIssue(
                    "back_wall_unconfirmed",
                    "needs_confirmation",
                    "задняя стенка не подтверждена исходными данными",
                    index,
                )
            )

        if doors > 0 and hinges_selected:
            module_hardware = (
                module.get("hardware") if isinstance(module.get("hardware"), dict) else {}
            )
            hinge_config = module_hardware.get("hinges") or hardware.get("hinges") or {}
            brand = str(
                hinge_config.get("brand") if isinstance(hinge_config, dict) else ""
            )
            need_per_door = hinges_per_door(height, brand.upper() or "FIRMAX")
            hinge_count = int(
                module.get("hinge_count")
                or module_hardware.get("hinge_count")
                or (hardware.get("hinge_count") if len(modules) == 1 else 0)
                or 0
            )
            if not hinge_count:
                # Расчётное количество петель из quantity_calc — не
                # подтверждённое количество установленных петель. Без явного
                # количества проверка невозможна — нужен технолог.
                issues.append(
                    CompletenessIssue(
                        "hinge_count_unconfirmed",
                        "needs_confirmation",
                        "количество установленных петель не подтверждено "
                        "(расчётное значение не считается подтверждением)",
                        index,
                    )
                )
            else:
                issues.extend(
                    CompletenessIssue(issue.code, issue.severity, issue.message, index)
                    for issue in check_hinges(
                        doors=doors,
                        hinge_count=hinge_count,
                        door_height_mm=height,
                        door_weight_kg=float(module.get("door_weight_kg") or 0),
                        required_per_door=need_per_door,
                    )
                )
        if drawers > 0 and drawers_selected:
            module_hardware = (
                module.get("hardware") if isinstance(module.get("hardware"), dict) else {}
            )
            series = (
                module_hardware.get("drawers")
                or module.get("drawer_system")
                or hardware.get("drawers")
                or {}
            )
            if isinstance(series, list):
                series = series[0] if series and isinstance(series[0], dict) else {}
            article = str(
                module.get("drawer_article")
                or (series.get("article") if isinstance(series, dict) else "")
                or ""
            )
            if series.get("max_width_mm") and series.get("max_load_kg"):
                issues.extend(
                    CompletenessIssue(issue.code, issue.severity, issue.message, index)
                    for issue in check_drawers(
                        drawers=drawers,
                        drawer_width_mm=width,
                        load_kg=float(series.get("load_kg") or 0),
                        series_max_width_mm=float(series["max_width_mm"]),
                        series_max_load_kg=float(series["max_load_kg"]),
                    )
                )
            else:
                suffix = f" (артикул {article})" if article else ""
                issues.append(
                    CompletenessIssue(
                        "drawer_series_data_missing",
                        "needs_confirmation",
                        "паспортная ширина/нагрузка системы ящиков не заданы — "
                        f"совместимость нельзя подтвердить{suffix}",
                        index,
                    )
                )

    if led:
        issues.extend(
            CompletenessIssue(issue.code, issue.severity, issue.message)
            for issue in check_led(
                LedSpec(
                    length_m=float(led.get("length_m") or 0),
                    strip_voltage=led.get("strip_voltage"),
                    psu_voltage=led.get("psu_voltage"),
                    psu_watt=float(led.get("psu_watt") or 100),
                    psu_count=int(led.get("psu_count") or 1),
                )
            )
        )

    blocking = [issue for issue in issues if issue.severity == "blocking"]
    return {
        "ok": not blocking,
        "issues": [issue.as_dict() for issue in issues],
        "blocking": len(blocking),
        "assumptions": sum(1 for issue in issues if issue.severity == "assumption"),
    }
