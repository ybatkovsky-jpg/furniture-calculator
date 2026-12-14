"""Корректная компоновка тестовой кухни БАЗИС.

В исходной сборке навесные шкафы стояли на уровне столешницы (y=858), а
угловой левый модуль — в середине ряда. Здесь:

* напольный ряд: база (x=0), тумба с ящиками (x=650), пенал (x=1300);
* навесной ряд поднят на y=1500: рабочая зона 1500−858 = 642 мм;
* угловой модуль `УГ-1Д-ЛЛ-лв` поставлен в левый угол (x=0), его левая
  сторона примыкает к стене x=0, а верхний шкаф — вплотную справа
  (x=550);
* пенал стоит в конце напольного ряда и примыкает к тумбе (x=1300);
* нижние и верхние модули не пересекаются по высоте.

Все преобразования — только перенос (без поворота и масштаба): реальные
контуры и ориентации панелей из БАЗИС не меняются.
"""

from __future__ import annotations

from dataclasses import dataclass

WORKTOP_TOP_MM = 858.0
WALL_CABINET_BOTTOM_MM = 1500.0
WORK_ZONE_MM = WALL_CABINET_BOTTOM_MM - WORKTOP_TOP_MM


@dataclass(frozen=True)
class ModulePlacement:
    key: str
    name: str
    width_mm: float
    height_mm: float
    depth_mm: float
    source_x_mm: float
    source_y_mm: float
    target_x_mm: float
    target_y_mm: float
    z_mm: float = 0.0

    @property
    def source_bounds(self) -> tuple[float, float, float, float, float, float]:
        return (
            self.source_x_mm, self.source_y_mm, self.z_mm,
            self.source_x_mm + self.width_mm,
            self.source_y_mm + self.height_mm,
            self.z_mm + self.depth_mm,
        )

    @property
    def target_bounds(self) -> tuple[float, float, float, float, float, float]:
        return (
            self.target_x_mm, self.target_y_mm, self.z_mm,
            self.target_x_mm + self.width_mm,
            self.target_y_mm + self.height_mm,
            self.z_mm + self.depth_mm,
        )

    @property
    def delta(self) -> tuple[float, float, float]:
        return (
            self.target_x_mm - self.source_x_mm,
            self.target_y_mm - self.source_y_mm,
            0.0,
        )


MODULES: tuple[ModulePlacement, ...] = (
    ModulePlacement("base", "База", 650, 858, 600, 0, 0, 0, 0),
    ModulePlacement("drawer", "Тумба с ящиками", 650, 858, 600, 650, 0, 650, 0),
    ModulePlacement("tall", "Пенал", 650, 2180, 600, 1300, 0, 1300, 0),
    ModulePlacement("upper", "Верхний шкаф", 450, 1080, 346, 0, 858, 550, 1500),
    ModulePlacement("corner", "Угловой шкаф", 550, 1080, 500, 650, 858, 0, 1500),
)


def _center(bounds: dict) -> list[float]:
    low = bounds.get("min") or [0, 0, 0]
    high = bounds.get("max") or [0, 0, 0]
    return [(float(low[i]) + float(high[i])) / 2 for i in range(3)]


def module_for_bounds(bounds: dict, tolerance: float = 1.0) -> ModulePlacement | None:
    """Модуль исходной сборки, внутри которого находится объект."""
    point = _center(bounds)
    for module in MODULES:
        x0, y0, z0, x1, y1, z1 = module.source_bounds
        if (x0 - tolerance <= point[0] <= x1 + tolerance
                and y0 - tolerance <= point[1] <= y1 + tolerance
                and z0 - tolerance <= point[2] <= z1 + tolerance):
            return module
    return None


def _shift_point(point: list[float], delta: tuple[float, float, float]) -> list[float]:
    return [float(point[i]) + delta[i] for i in range(3)]


def apply_kitchen_layout(tree: dict) -> dict:
    """Перенести модули исходной сборки в целевую компоновку.

    Дерево не мутируется: возвращается копия. Объекты вне известных модулей
    остаются на месте, чтобы не потерять доказательства.
    """
    import copy

    result = copy.deepcopy(tree)
    deltas: dict[str, tuple[float, float, float]] = {
        module.key: module.delta for module in MODULES
    }
    for obj in result.get("objects") or []:
        bounds = obj.get("bounds_mm")
        if not isinstance(bounds, dict):
            continue
        module = module_for_bounds(bounds)
        if module is None:
            continue
        delta = deltas[module.key]
        if delta == (0.0, 0.0, 0.0):
            continue
        obj["bounds_mm"] = {
            "min": _shift_point(bounds["min"], delta),
            "max": _shift_point(bounds["max"], delta),
        }
        transform = obj.get("transform")
        if isinstance(transform, dict) and isinstance(transform.get("origin"), list):
            transform["origin"] = _shift_point(transform["origin"], delta)
        if obj.get("gx") is not None:
            obj["gx"] = float(obj["gx"]) + delta[0]
            obj["gy"] = float(obj["gy"]) + delta[1]
            obj["gz"] = float(obj["gz"]) + delta[2]
    for record in result.get("panels") or []:
        bounds = {
            "min": [record.get("gx", 0), record.get("gy", 0), record.get("gz", 0)],
            "max": [record.get("gx2", 0), record.get("gy2", 0), record.get("gz2", 0)],
        }
        module = module_for_bounds(bounds)
        if module is None:
            continue
        delta = deltas[module.key]
        if delta == (0.0, 0.0, 0.0):
            continue
        for key in ("gx", "gy", "gz", "gx2", "gy2", "gz2"):
            if record.get(key) is not None:
                record[key] = float(record[key]) + delta["xyz".index(key[1]) if key.startswith("g") else 0]
        transform = record.get("transform")
        if isinstance(transform, dict) and isinstance(transform.get("origin"), list):
            transform["origin"] = _shift_point(transform["origin"], delta)
    return result


def layout_checks() -> list[str]:
    """Проверки, которые обязательны для тестовой кухни."""
    problems: list[str] = []
    by_key = {module.key: module for module in MODULES}
    base = by_key["base"]
    upper = by_key["upper"]
    corner = by_key["corner"]
    tall = by_key["tall"]
    drawer = by_key["drawer"]
    if upper.target_y_mm < WORKTOP_TOP_MM + 500:
        problems.append("верхний шкаф заходит в рабочую зону")
    if corner.target_y_mm != upper.target_y_mm:
        problems.append("верхний и угловой шкаф на разной высоте")
    if upper.target_x_mm != corner.target_x_mm + corner.width_mm:
        problems.append("верхний шкаф не примыкает к угловому")
    if corner.target_x_mm != 0:
        problems.append("левый угловой модуль не в левом углу")
    if tall.target_x_mm != drawer.target_x_mm + drawer.width_mm:
        problems.append("пенал не примыкает к напольному ряду")
    if base.target_x_mm != 0:
        problems.append("база не в начале напольного ряда")
    # Напольные и навесные не должны пересекаться по высоте.
    floor_top = max(m.target_y_mm + m.height_mm for m in (base, drawer))
    wall_bottom = min(m.target_y_mm for m in (upper, corner))
    if wall_bottom < floor_top:
        problems.append("навесные шкафы пересекают напольные")
    return problems
