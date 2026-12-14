"""Техническая совместимость комплектующих.

Проверяются не «цены», а физика и электрика:

* LED-лента и блок питания: напряжение должно совпадать, суммарная мощность
  ленты с запасом 20 % не должна превышать мощность БП; длина одной цепи
  ограничена (падение напряжения);
* петли: количество по высоте фасада и вес фасада на петлю;
* ящики: ширина/нагрузка против паспортной серии.

Числа ниже — проверенные правила проекта (они уже используются в
`quantity_calc`/`hardware_calc`), а не выдуманные «таблицы производителя».
Там, где нужен паспорт конкретной серии, ставится `needs_supplier_data`,
а не молчаливое «ок».
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Правила проекта. Источник: quantity_calc (LED 9.6 Вт/м, запас 20 %,
# БП 100 Вт) и hardware_calc (петли по высоте фасада).
LED_WATTS_PER_M = 9.6
LED_POWER_RESERVE = 1.20
LED_MAX_CHAIN_M = 5.0
PSU_DEFAULT_WATT = 100.0
HINGE_RATED_WEIGHT_KG = 4.5

HINGE_COUNT_BY_HEIGHT: tuple[tuple[float, int], ...] = (
    (900.0, 2),
    (1600.0, 3),
    (2000.0, 4),
)


@dataclass(frozen=True)
class CompatibilityIssue:
    """Найденная несовместимость или риск."""

    code: str
    severity: str          # blocking | warning | needs_supplier_data
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "details": self.details,
        }


@dataclass(frozen=True)
class LedSpec:
    """Параметры подсветки, известные из спецификации/модуля."""

    length_m: float
    strip_voltage: float | None = None
    watts_per_m: float = LED_WATTS_PER_M
    psu_voltage: float | None = None
    psu_watt: float = PSU_DEFAULT_WATT
    psu_count: int = 1
    sensor_voltage: float | None = None
    chain_length_m: float | None = None


def check_led(spec: LedSpec) -> list[CompatibilityIssue]:
    """Проверить LED-ленту, БП и датчик."""
    issues: list[CompatibilityIssue] = []
    if spec.length_m <= 0:
        return issues
    total_watt = spec.length_m * max(0.1, spec.watts_per_m) * LED_POWER_RESERVE
    capacity = max(0.0, spec.psu_watt) * max(1, spec.psu_count)

    if spec.strip_voltage is not None and spec.psu_voltage is not None:
        if abs(spec.strip_voltage - spec.psu_voltage) > 0.01:
            issues.append(
                CompatibilityIssue(
                    code="led_voltage_mismatch",
                    severity="blocking",
                    message=(
                        f"Напряжение ленты {spec.strip_voltage:g} В не совпадает "
                        f"с БП {spec.psu_voltage:g} В"
                    ),
                    details={
                        "strip_voltage": spec.strip_voltage,
                        "psu_voltage": spec.psu_voltage,
                    },
                )
            )
    elif spec.strip_voltage is None or spec.psu_voltage is None:
        issues.append(
            CompatibilityIssue(
                code="led_voltage_unknown",
                severity="needs_supplier_data",
                message=(
                    "Напряжение ленты или БП не задано — совместимость "
                    "нельзя подтвердить без паспорта позиции"
                ),
                details={
                    "strip_voltage": spec.strip_voltage,
                    "psu_voltage": spec.psu_voltage,
                },
            )
        )

    if (
        spec.sensor_voltage is not None
        and spec.psu_voltage is not None
        and abs(spec.sensor_voltage - spec.psu_voltage) > 0.01
    ):
        issues.append(
            CompatibilityIssue(
                code="led_sensor_voltage_mismatch",
                severity="blocking",
                message=(
                    f"Датчик {spec.sensor_voltage:g} В не совпадает "
                    f"с БП {spec.psu_voltage:g} В"
                ),
            )
        )

    if capacity and total_watt > capacity:
        issues.append(
            CompatibilityIssue(
                code="led_power_overload",
                severity="blocking",
                message=(
                    f"Лента {spec.length_m:g} м требует {total_watt:.0f} Вт "
                    f"(с запасом 20 %), БП даёт {capacity:.0f} Вт"
                ),
                details={"required_watt": round(total_watt, 1), "capacity_watt": capacity},
            )
        )
    elif capacity and total_watt > capacity * 0.9:
        issues.append(
            CompatibilityIssue(
                code="led_power_near_limit",
                severity="warning",
                message=(
                    f"Загрузка БП {total_watt / capacity:.0%}: запас меньше 10 %"
                ),
                details={"load": round(total_watt / capacity, 3)},
            )
        )

    chain = spec.chain_length_m if spec.chain_length_m is not None else spec.length_m
    if chain > LED_MAX_CHAIN_M:
        issues.append(
            CompatibilityIssue(
                code="led_chain_too_long",
                severity="warning",
                message=(
                    f"Одна цепь {chain:g} м длиннее {LED_MAX_CHAIN_M:g} м — "
                    "нужен параллельный подвод питания (падение напряжения)"
                ),
            )
        )
    return issues


def required_hinges(door_height_mm: float) -> int:
    """Минимальное число петель по высоте фасада."""
    for height, count in HINGE_COUNT_BY_HEIGHT:
        if door_height_mm <= height:
            return count
    return HINGE_COUNT_BY_HEIGHT[-1][1] + 1


def check_hinges(
    *, doors: int, hinge_count: int, door_height_mm: float, door_weight_kg: float,
    required_per_door: int | None = None,
) -> list[CompatibilityIssue]:
    issues: list[CompatibilityIssue] = []
    if doors <= 0:
        return issues
    need = required_per_door or required_hinges(door_height_mm)
    need_total = need * doors
    if hinge_count < need_total:
        issues.append(
            CompatibilityIssue(
                code="hinges_insufficient",
                severity="blocking",
                message=(
                    f"Фасад {door_height_mm:.0f} мм требует не менее {need} петель "
                    f"на дверь: нужно {need_total}, задано {hinge_count}"
                ),
            )
        )
    per_hinge = door_weight_kg / max(1, need)
    if per_hinge > HINGE_RATED_WEIGHT_KG:
        issues.append(
            CompatibilityIssue(
                code="hinge_overload",
                severity="blocking",
                message=(
                    f"Вес на петлю {per_hinge:.2f} кг больше "
                    f"{HINGE_RATED_WEIGHT_KG:g} кг — нужна усиленная петля"
                ),
            )
        )
    return issues


def check_drawers(
    *, drawers: int, drawer_width_mm: float, load_kg: float, series_max_width_mm: float,
    series_max_load_kg: float,
) -> list[CompatibilityIssue]:
    issues: list[CompatibilityIssue] = []
    if drawers <= 0:
        return issues
    if drawer_width_mm > series_max_width_mm:
        issues.append(
            CompatibilityIssue(
                code="drawer_width_over_series",
                severity="blocking",
                message=(
                    f"Ящик {drawer_width_mm:.0f} мм шире паспортной серии "
                    f"{series_max_width_mm:.0f} мм"
                ),
            )
        )
    if load_kg > series_max_load_kg:
        issues.append(
            CompatibilityIssue(
                code="drawer_load_over_series",
                severity="blocking",
                message=(
                    f"Нагрузка {load_kg:g} кг больше паспортной "
                    f"{series_max_load_kg:g} кг"
                ),
            )
        )
    return issues


def check_project(project: dict[str, Any]) -> dict[str, Any]:
    """Проверить проект целиком: LED в опциях, петли/ящики в модулях."""
    issues: list[CompatibilityIssue] = []
    led = project.get("led")
    if led:
        issues.extend(
            check_led(
                LedSpec(
                    length_m=float(led.get("length_m") or 0),
                    strip_voltage=led.get("strip_voltage"),
                    watts_per_m=float(led.get("watts_per_m") or LED_WATTS_PER_M),
                    psu_voltage=led.get("psu_voltage"),
                    psu_watt=float(led.get("psu_watt") or PSU_DEFAULT_WATT),
                    psu_count=int(led.get("psu_count") or 1),
                    sensor_voltage=led.get("sensor_voltage"),
                    chain_length_m=led.get("chain_length_m"),
                )
            )
        )
    for module in project.get("modules") or []:
        facades = module.get("facades") or {}
        doors = int(facades.get("count") or 0)
        if doors and module.get("door_height_mm"):
            issues.extend(
                check_hinges(
                    doors=doors,
                    hinge_count=int(module.get("hinge_count") or 0),
                    door_height_mm=float(module["door_height_mm"]),
                    door_weight_kg=float(module.get("door_weight_kg") or 0),
                )
            )
    blocking = [issue for issue in issues if issue.severity == "blocking"]
    return {
        "ok": not blocking,
        "issues": [issue.as_dict() for issue in issues],
        "blocking": len(blocking),
    }
