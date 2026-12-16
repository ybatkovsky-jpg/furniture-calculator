"""Геометрическая группировка наблюдений распознавания в корпуса.

Наблюдение модели — это видимый элемент (дверь, стекло, ящик, ниша,
встроенная техника, панель), а не обязательно отдельный корпус. Модуль
отделяет геометрию (проценты bbox, зоны, соседство) от метрического
масштаба: группировка работает и без размеров листа, а миллиметры
появляются только после подтверждения общего габарита.

Правила намеренно не привязаны к числу корпусов конкретного чертежа:

* каждый корпус — самостоятельный объект;
* двери/стёкла/ящики/ниши/техника/панели — его дочерние элементы;
* вертикально поставленные друг на друга элементы с общей осью X
  (ящики, техника, дверь над дверью) относятся к одному корпусу;
* соседние одинаковые фасады объединяются только когда между ними
  геометрический шов (зазор меньше порога, пропорционального ширине
  фасада), а не произвольная щель между корпусами;
* элементы, для которых нет подтверждённого шва, остаются отдельными
  корпусами — менеджер может подтвердить или исправить границы;
* корпус с одними ящиками, нишами, техникой или без фасадов не
  отбрасывается;
* явные границы (`modules`/наблюдения kind="carcass") имеют приоритет
  над автообъединением.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

DOOR_KINDS = frozenset({"door", "glass"})
CHILD_KINDS = frozenset({
    "door", "glass", "drawer", "niche", "appliance", "panel",
})
CARCASS_KINDS = frozenset({"carcass", "cabinet", "body", "module"})


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def _normalized_zone(value: Any) -> str:
    zone = str(value or "lower").strip().lower()
    return zone if zone in {"lower", "upper", "penal"} else "lower"


def _normalized_kind(value: Any) -> str:
    return str(value or "door").strip().lower() or "door"


@dataclass
class FrontObservation:
    """Одно наблюдение видимого элемента (проценты + необязательные мм)."""

    index: int
    zone: str
    kind: str
    bbox_x_pct: float
    bbox_w_pct: float
    bbox_y_pct: float | None = None
    bbox_h_pct: float | None = None
    width_mm: int = 0
    height_mm: int = 0
    is_glass: bool = False
    is_corner: bool = False
    drawer_count: int = 0
    carcass_id: str | None = None
    opening: str | None = None
    synthetic: bool = False
    # Исходный ID фасада в ответе модели. `index` — внутренний уникальный
    # ключ группировки, который может переназначаться; source_index
    # сохраняется при фильтрации, сортировке и выборе проекции.
    source_index: int | None = None
    # Происхождение элемента:
    # recognized — прямое наблюдение модели;
    # proposed   — программное предложение (синтетическая створка, деление);
    # confirmed  — подтверждено/исправлено менеджером.
    origin: str = "recognized"

    def __post_init__(self) -> None:
        self.zone = _normalized_zone(self.zone)
        self.kind = _normalized_kind(self.kind)
        if self.origin not in {"recognized", "proposed", "confirmed"}:
            self.origin = "recognized"
        if self.synthetic and self.origin == "recognized":
            # Синтетический элемент не является прямым наблюдением модели.
            self.origin = "proposed"
        if self.is_glass and self.kind == "door":
            self.kind = "glass"

    @property
    def x1(self) -> float:
        return self.bbox_x_pct + self.bbox_w_pct

    @property
    def y1(self) -> float | None:
        if self.bbox_y_pct is None or self.bbox_h_pct is None:
            return None
        return self.bbox_y_pct + self.bbox_h_pct

    @property
    def geometry_complete(self) -> bool:
        return (
            self.bbox_y_pct is not None
            and self.bbox_h_pct is not None
            and self.bbox_h_pct > 0
            and self.bbox_w_pct > 0
        )

    @property
    def is_door_like(self) -> bool:
        return self.kind in DOOR_KINDS

    def bbox_dict(self) -> dict[str, Any]:
        """Границы наблюдения в процентах листа.

        Тот же контракт, что и у `CarcassGroup.bbox_dict`, чтобы UI и
        повторная обработка могли работать с любым уровнем одинаково.
        """
        complete = self.geometry_complete
        return {
            "x": round(self.bbox_x_pct, 3),
            "y": round(self.bbox_y_pct, 3) if self.bbox_y_pct is not None else None,
            "w": round(self.bbox_w_pct, 3),
            "h": round(self.bbox_h_pct, 3) if self.bbox_h_pct is not None else None,
            "source": "observation_geometry",
            "complete": complete,
            "id": self.source_index if self.source_index is not None else self.index,
            "index": self.index,
            "source_index": self.source_index,
            "kind": self.kind,
            "zone": self.zone,
            "origin": self.origin,
            "synthetic": bool(self.synthetic),
        }

    def child_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "source_index": self.source_index,
            "kind": self.kind,
            "zone": self.zone,
            "bbox_pct": {
                "x": self.bbox_x_pct,
                "y": self.bbox_y_pct,
                "w": self.bbox_w_pct,
                "h": self.bbox_h_pct,
            },
            "width_mm": self.width_mm or None,
            "height_mm": self.height_mm or None,
            "is_glass": bool(self.is_glass),
            "drawer_count": int(self.drawer_count or 0),
            "carcass_id": self.carcass_id,
            "opening": self.opening,
            "synthetic": bool(self.synthetic),
            "origin": self.origin,
        }


@dataclass
class CarcassGroup:
    """Корпус: самостоятельный объект с дочерними элементами."""

    zone: str
    children: list[FrontObservation] = field(default_factory=list)
    explicit: bool = False
    confirmed_type: str | None = None
    confirmed_bbox: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)
    origin: str = "recognized"

    @property
    def door_count(self) -> int:
        return sum(1 for item in self.children if item.is_door_like)

    @property
    def glass_count(self) -> int:
        return sum(
            1 for item in self.children
            if item.is_door_like and (item.is_glass or item.kind == "glass")
        )

    @property
    def drawer_count(self) -> int:
        return sum(
            max(1, int(item.drawer_count or 0))
            for item in self.children if item.drawer_count
        )

    @property
    def niche_count(self) -> int:
        return sum(1 for item in self.children if item.kind == "niche")

    @property
    def appliance_count(self) -> int:
        return sum(1 for item in self.children if item.kind == "appliance")

    @property
    def panel_count(self) -> int:
        return sum(1 for item in self.children if item.kind == "panel")

    @property
    def has_corner(self) -> bool:
        return any(item.is_corner for item in self.children)

    @property
    def has_geometry(self) -> bool:
        return bool(self.children) and all(
            item.geometry_complete for item in self.children
        )

    @property
    def width_pct(self) -> float:
        if self.confirmed_bbox and self.confirmed_bbox.get("w") is not None:
            return float(self.confirmed_bbox["w"])
        if not self.children:
            return 0.0
        widths = [
            item.bbox_w_pct for item in self.children
            if item.bbox_w_pct and item.bbox_w_pct > 0
        ]
        if not widths:
            return 0.0
        if self.has_geometry:
            return max(item.x1 for item in self.children) - min(
                item.bbox_x_pct for item in self.children
            )
        # Без вертикальной геометрии старые ответы перечисляют фасады
        # последовательно; сумма ширин — единственная доступная оценка.
        return sum(widths)

    @property
    def height_pct(self) -> float:
        if self.confirmed_bbox and self.confirmed_bbox.get("h") is not None:
            return float(self.confirmed_bbox["h"])
        if not self.children:
            return 0.0
        if not self.has_geometry:
            return 0.0
        return max(item.y1 or 0.0 for item in self.children) - min(
            item.bbox_y_pct or 0.0 for item in self.children
        )

    def bbox_dict(self) -> dict[str, Any]:
        if self.confirmed_bbox:
            return {
                "x": self.confirmed_bbox.get("x"),
                "y": self.confirmed_bbox.get("y"),
                "w": self.confirmed_bbox.get("w"),
                "h": self.confirmed_bbox.get("h"),
                "source": "confirmed_carcass",
                "complete": (
                    self.confirmed_bbox.get("y") is not None
                    and self.confirmed_bbox.get("h") is not None
                ),
            }
        if not self.children:
            return {
                "x": None, "y": None, "w": None, "h": None,
                "source": "observation_geometry", "complete": False,
            }
        left = min(item.bbox_x_pct for item in self.children)
        right = max(item.x1 for item in self.children)
        tops = [item.bbox_y_pct for item in self.children]
        bottoms = [item.y1 for item in self.children]
        complete = all(
            value is not None for value in tops + bottoms
        )
        return {
            "x": round(left, 3),
            "y": round(min(tops), 3) if complete else None,  # type: ignore[arg-type]
            "w": round(right - left, 3),
            "h": (
                round(max(bottoms) - min(tops), 3)  # type: ignore[arg-type]
                if complete else None
            ),
            "source": "observation_geometry",
            "complete": complete,
        }

    @property
    def module_type_hint(self) -> str:
        if self.confirmed_type:
            return self.confirmed_type
        if self.has_corner:
            return "corner"
        if self.zone == "penal":
            return "penal"
        if self.zone == "upper":
            return "upper_base"
        if self.door_count > 0:
            return "lower_base"
        if self.niche_count > 0 and self.drawer_count == 0 and self.appliance_count == 0:
            return "open_unit"
        if self.drawer_count > 0 or self.appliance_count > 0:
            return "lower_base"
        if self.panel_count > 0:
            return "open_unit"
        return "open_unit"

    def as_draft(self) -> dict[str, Any]:
        return {
            "zone": self.zone,
            "type": self.module_type_hint,
            "bbox_pct": self.bbox_dict(),
            "children": [item.child_dict() for item in self.children],
            "door_count": self.door_count,
            "glass_count": self.glass_count,
            "drawer_count": self.drawer_count,
            "niche_count": self.niche_count,
            "appliance_count": self.appliance_count,
            "panel_count": self.panel_count,
            "open": self.door_count == 0 and self.drawer_count == 0,
            "explicit": self.explicit,
            "origin": self.origin,
        }


def _x_overlap_ratio(a: FrontObservation, b: FrontObservation) -> float:
    if a.bbox_w_pct <= 0 or b.bbox_w_pct <= 0:
        return 0.0
    left = max(a.bbox_x_pct, b.bbox_x_pct)
    right = min(a.x1, b.x1)
    if right <= left:
        return 0.0
    return (right - left) / min(a.bbox_w_pct, b.bbox_w_pct)


def _y_overlap_ratio(a: FrontObservation, b: FrontObservation) -> float:
    if not (a.geometry_complete and b.geometry_complete):
        return 0.0
    left = max(a.bbox_y_pct or 0.0, b.bbox_y_pct or 0.0)
    right = min(a.y1 or 0.0, b.y1 or 0.0)
    if right <= left:
        return 0.0
    return (right - left) / min(a.bbox_h_pct or 0.0, b.bbox_h_pct or 0.0)


def _vertical_gap(a: FrontObservation, b: FrontObservation) -> float | None:
    if not (a.geometry_complete and b.geometry_complete):
        return None
    top = max(a.bbox_y_pct or 0.0, b.bbox_y_pct or 0.0)
    bottom = min(a.y1 or 0.0, b.y1 or 0.0)
    if bottom >= top:
        return 0.0
    return max(
        (b.bbox_y_pct or 0.0) - (a.y1 or 0.0),
        (a.bbox_y_pct or 0.0) - (b.y1 or 0.0),
        0.0,
    )


def _same_band(a: FrontObservation, b: FrontObservation) -> bool:
    if not (a.geometry_complete and b.geometry_complete):
        return True
    tolerance = max(0.75, 0.15 * min(a.bbox_h_pct or 0.0, b.bbox_h_pct or 0.0))
    return (
        abs((a.bbox_y_pct or 0.0) - (b.bbox_y_pct or 0.0)) <= tolerance
        and abs((a.y1 or 0.0) - (b.y1 or 0.0)) <= tolerance
    )


def _similar_width(a: FrontObservation, b: FrontObservation) -> bool:
    if a.width_mm > 0 and b.width_mm > 0:
        return abs(a.width_mm - b.width_mm) <= 30
    if a.bbox_w_pct > 0 and b.bbox_w_pct > 0:
        return abs(a.bbox_w_pct - b.bbox_w_pct) <= 0.75
    return True


def _can_join(a: FrontObservation, b: FrontObservation) -> bool:
    """Проверить, принадлежат ли два наблюдения одному корпусу."""
    if a.zone != b.zone or a.is_corner or b.is_corner:
        return False
    if a.zone == "penal" and not (a.geometry_complete and b.geometry_complete):
        # Без геометрии несколько пенальных дверей — не доказательство
        # одного корпуса (исторические ответы перечисляют их отдельно).
        return False

    overlap_x = _x_overlap_ratio(a, b)
    if overlap_x >= 0.5:
        if a.geometry_complete and b.geometry_complete:
            if _y_overlap_ratio(a, b) >= 0.5:
                # Наложение bbox одного типа — дубль/повтор, но разные
                # элементы (дверь поверх ниши/техники) не сливаем.
                return (
                    a.kind == b.kind
                    and a.is_glass == b.is_glass
                    and _similar_width(a, b)
                )
            gap = _vertical_gap(a, b)
            tolerance = max(
                0.5,
                0.15 * min(a.bbox_h_pct or 0.0, b.bbox_h_pct or 0.0),
            )
            return gap is not None and gap <= tolerance
        # Старые ответы без y/h: одинаковые по типу и ширине фасады.
        return (
            a.kind == b.kind
            and a.is_glass == b.is_glass
            and _similar_width(a, b)
        )

    # Горизонтальный шов (или соседство вплотную).
    if not _same_band(a, b):
        return False
    if not (a.is_door_like and b.is_door_like):
        # Ящики/ниши/техника рядом — разные объекты, если не доказано
        # наложение по X (вертикальная стопка выше).
        return False
    if a.is_glass != b.is_glass:
        return False

    gap = max(
        b.bbox_x_pct - a.x1,
        a.bbox_x_pct - b.x1,
        0.0,
    )
    if not (a.geometry_complete and b.geometry_complete):
        return gap <= 3.0 and _similar_width(a, b)
    tolerance = max(
        0.25,
        0.2 * min(a.bbox_w_pct or 0.0, b.bbox_w_pct or 0.0),
    )
    return gap <= tolerance


def _union(a: FrontObservation, b: FrontObservation) -> str:
    return (
        "шов фасадов: ширина фасада и общая полоса по Y подтверждают "
        "один корпус"
        if a.geometry_complete and b.geometry_complete and _y_overlap_ratio(a, b) >= 0.5
        else "общая ось X и примыкание по вертикали"
    )


def _confirmed_carcasses(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Явно подтверждённые корпуса из ответа/правки менеджера."""
    result: list[dict[str, Any]] = []
    for key in ("carcasses", "confirmed_carcasses", "modules"):
        values = raw.get(key)
        if not isinstance(values, list):
            continue
        for value in values:
            if not isinstance(value, dict):
                continue
            bbox = value.get("bbox") if isinstance(value.get("bbox"), dict) else value
            try:
                x = float(
                    bbox.get("x")
                    if bbox.get("x") is not None
                    else bbox.get("bbox_x_pct")
                )
                w = float(
                    bbox.get("w")
                    if bbox.get("w") is not None
                    else bbox.get("bbox_w_pct")
                )
            except (TypeError, ValueError):
                continue
            y_raw = bbox.get("y") if bbox.get("y") is not None else bbox.get("bbox_y_pct")
            h_raw = bbox.get("h") if bbox.get("h") is not None else bbox.get("bbox_h_pct")
            try:
                y = float(y_raw) if y_raw is not None else None
                h = float(h_raw) if h_raw is not None else None
            except (TypeError, ValueError):
                y = h = None
            if not (isfinite(x) and isfinite(w) and w > 0):
                continue
            result.append({
                "id": (
                    str(value.get("id")) if value.get("id") is not None else None
                ),
                "type": value.get("type") or value.get("module_type"),
                "zone": _normalized_zone(value.get("zone")),
                "bbox": {"x": x, "y": y, "w": w, "h": h},
            })
        if result:
            break
    return result


def _source_index(item: dict[str, Any], fallback: int) -> int:
    """Исходный ID фасада: явный source_index/id/индекс или позиция в списке."""
    for key in ("source_index", "facade_index", "index", "facade_id", "id"):
        value = item.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            continue
        if number > 0:
            return number
    return fallback


def _observation_origin(item: dict[str, Any]) -> str:
    origin = str(item.get("origin") or item.get("source_kind") or "").strip().lower()
    if origin in {"recognized", "proposed", "confirmed"}:
        return origin
    if item.get("confirmed_by_manager") or item.get("manager_confirmed"):
        return "confirmed"
    if item.get("synthetic") or item.get("proposed"):
        return "proposed"
    return "recognized"


def _observation_from_dict(
    item: dict[str, Any],
    index: int,
    *,
    glass_indices: set[int],
    drawer_indices: set[int],
    drawer_counts: dict[int, int],
) -> FrontObservation | None:
    if not isinstance(item, dict):
        return None
    kind = _normalized_kind(item.get("kind") or item.get("element_kind"))
    if kind in CARCASS_KINDS:
        return None
    if kind not in CHILD_KINDS:
        # Неизвестный тип не теряем и не считаем дверью.
        kind = "panel"
    try:
        x = float(item.get("bbox_x_pct", 0))
        w = float(item.get("bbox_w_pct", 0))
    except (TypeError, ValueError):
        return None
    if not (isfinite(x) and isfinite(w)):
        return None
    y_raw = item.get("bbox_y_pct")
    h_raw = item.get("bbox_h_pct")
    try:
        y = float(y_raw) if y_raw is not None else None
        h = float(h_raw) if h_raw is not None else None
    except (TypeError, ValueError):
        y = h = None
    if y is not None and not isfinite(y):
        y = None
    if h is not None and (not isfinite(h) or h <= 0):
        h = None

    drawer_count = 0
    if kind == "drawer" or index in drawer_indices:
        drawer_count = max(1, int(drawer_counts.get(index, 1) or 1))
    is_glass = bool(index in glass_indices or kind == "glass")
    if is_glass and kind == "door":
        kind = "door"
    return FrontObservation(
        index=index,
        source_index=_source_index(item, index),
        zone=item.get("zone"),
        kind=kind,
        bbox_x_pct=x,
        bbox_w_pct=w,
        bbox_y_pct=y,
        bbox_h_pct=h,
        is_glass=is_glass,
        is_corner=bool(item.get("is_corner", False)),
        drawer_count=drawer_count,
        carcass_id=(
            str(item.get("carcass_id") or item.get("parent_id"))
            if item.get("carcass_id") or item.get("parent_id") else None
        ),
        opening=(
            str(item.get("opening") or item.get("handle_mode") or "").strip().lower()
            or None
        ),
        origin=_observation_origin(item),
        synthetic=bool(item.get("synthetic", False)),
    )


def observations_from_raw(raw: dict[str, Any]) -> tuple[list[FrontObservation], dict[str, Any]]:
    """Разобрать сохранённый ответ модели в наблюдения.

    Возвращает наблюдения и учёт исходных объектов: какие элементы были
    корпусами, какие дочерними, сколько не удалось разобрать.
    """
    facades = raw.get("facades")
    if not isinstance(facades, list):
        facades = []
    glass = {
        int(value) for value in (raw.get("has_glass_facades") or [])
        if str(value).lstrip("-").isdigit()
    }
    drawers = {
        int(value) for value in (raw.get("drawer_indices") or [])
        if str(value).lstrip("-").isdigit()
    }
    counts: dict[int, int] = {}
    raw_counts = raw.get("drawer_counts")
    if isinstance(raw_counts, dict):
        for key, value in raw_counts.items():
            try:
                counts[int(key)] = max(1, int(value))
            except (TypeError, ValueError):
                continue
    observations: list[FrontObservation] = []
    explicit_carcasses: list[FrontObservation] = []
    for index, item in enumerate(facades, start=1):
        if isinstance(item, dict) and _normalized_kind(
            item.get("kind") or item.get("element_kind")
        ) in CARCASS_KINDS:
            carcass = _observation_from_carcass(item, index)
            if carcass is not None:
                explicit_carcasses.append(carcass)
            continue
        observation = _observation_from_dict(
            item, index,
            glass_indices=glass,
            drawer_indices=drawers,
            drawer_counts=counts,
        )
        if observation is not None:
            observations.append(observation)
    accounting = {
        "raw_facades": len(facades),
        "parsed_observations": len(observations),
        "explicit_carcasses": len(explicit_carcasses),
        "unparsed": len(facades) - len(observations) - len(explicit_carcasses),
    }
    return observations, {
        "accounting": accounting,
        "explicit_carcasses": explicit_carcasses,
        "glass_indices": glass,
        "drawer_indices": drawers,
        "drawer_counts": counts,
    }


def _observation_from_carcass(
    item: dict[str, Any], index: int
) -> FrontObservation | None:
    try:
        x = float(item.get("bbox_x_pct", 0))
        w = float(item.get("bbox_w_pct", 0))
    except (TypeError, ValueError):
        return None
    if not (isfinite(x) and isfinite(w)):
        return None
    y_raw = item.get("bbox_y_pct")
    h_raw = item.get("bbox_h_pct")
    try:
        y = float(y_raw) if y_raw is not None else None
        h = float(h_raw) if h_raw is not None else None
    except (TypeError, ValueError):
        y = h = None
    return FrontObservation(
        index=index,
        source_index=_source_index(item, index),
        zone=item.get("zone"),
        kind="carcass",
        bbox_x_pct=x,
        bbox_w_pct=w,
        bbox_y_pct=y,
        bbox_h_pct=h,
        is_corner=bool(item.get("is_corner", False)),
        origin=_observation_origin(item),
        synthetic=bool(item.get("synthetic", False)),
    )


def group_observations(
    observations: list[FrontObservation],
    *,
    explicit_carcasses: list[FrontObservation] | None = None,
    confirmed_carcasses: list[dict[str, Any]] | None = None,
    explained_merges: list[dict[str, Any]] | None = None,
) -> list[CarcassGroup]:
    """Сгруппировать наблюдения в корпуса независимо от метрического масштаба."""
    observations = [item for item in observations if item is not None]
    groups: list[CarcassGroup] = []
    assigned: set[int] = set()

    # 1. Явные корпуса из наблюдений kind="carcass".
    for boundary in explicit_carcasses or []:
        children = [
            item for item in observations
            if _inside(item, boundary)
        ]
        for item in children:
            assigned.add(item.index)
        groups.append(CarcassGroup(
            zone=boundary.zone,
            children=children,
            explicit=True,
            confirmed_type=None,
            confirmed_bbox=boundary.bbox_dict(),
            origin=boundary.origin,
        ))

    # 2. Подтверждённые модули (например, из modules с bbox).
    for confirmed in confirmed_carcasses or []:
        bbox = confirmed.get("bbox") or {}
        if not isinstance(bbox, dict):
            continue
        boundary = FrontObservation(
            index=0,
            zone=confirmed.get("zone"),
            kind="carcass",
            bbox_x_pct=float(bbox.get("x") or 0),
            bbox_w_pct=float(bbox.get("w") or 0),
            bbox_y_pct=(
                float(bbox["y"]) if bbox.get("y") is not None else None
            ),
            bbox_h_pct=(
                float(bbox["h"]) if bbox.get("h") is not None else None
            ),
        )
        confirmed_id = confirmed.get("id")
        children = [
            item for item in observations
            if item.index not in assigned and (
                (
                    confirmed_id is not None
                    and item.carcass_id == str(confirmed_id)
                )
                or (
                    not item.carcass_id
                    and _inside(item, boundary)
                )
            )
        ]
        for item in children:
            assigned.add(item.index)
        groups.append(CarcassGroup(
            zone=boundary.zone,
            children=children,
            explicit=True,
            confirmed_type=confirmed.get("type"),
            confirmed_bbox={
                "x": boundary.bbox_x_pct,
                "y": boundary.bbox_y_pct,
                "w": boundary.bbox_w_pct,
                "h": boundary.bbox_h_pct,
            },
            origin="confirmed",
        ))

    # 3. Автоматическая геометрическая группировка оставшихся наблюдений.
    remaining = [item for item in observations if item.index not in assigned]
    parent = {item.index: item.index for item in remaining}

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(a: int, b: int) -> None:
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            parent[root_b] = root_a

    # Наблюдения второго прохода уже привязаны к подтверждённому корпусу
    # (carcass_id/parent_id): их границы не пересчитываются эвристикой шва.
    by_carcass: dict[str, list[FrontObservation]] = {}
    for item in remaining:
        if item.carcass_id:
            by_carcass.setdefault(item.carcass_id, []).append(item)
    for linked in by_carcass.values():
        for item in linked[1:]:
            union(linked[0].index, item.index)

    for i, first in enumerate(remaining):
        for second in remaining[i + 1:]:
            if (
                first.carcass_id
                and second.carcass_id
                and first.carcass_id != second.carcass_id
            ):
                continue
            if first.carcass_id and first.carcass_id == second.carcass_id:
                continue
            if not _can_join(first, second):
                continue
            union(first.index, second.index)
            if explained_merges is not None:
                explained_merges.append({
                    "left": first.index,
                    "right": second.index,
                    "reason": _union(first, second),
                    "zone": first.zone,
                })

    buckets: dict[int, list[FrontObservation]] = {}
    for item in remaining:
        buckets.setdefault(find(item.index), []).append(item)
    for children in buckets.values():
        children.sort(key=lambda item: (item.bbox_x_pct, item.bbox_y_pct or 0.0))
        origins = {item.origin for item in children}
        if origins == {"confirmed"}:
            origin = "confirmed"
        elif "proposed" in origins or any(item.synthetic for item in children):
            origin = "proposed"
        else:
            origin = "recognized"
        groups.append(CarcassGroup(
            zone=children[0].zone if children else "lower",
            children=children,
            origin=origin,
        ))

    order = {"lower": 0, "upper": 1, "penal": 2}
    groups.sort(key=lambda group: (
        order.get(group.zone, 0),
        min((item.bbox_x_pct for item in group.children), default=0.0),
        min((item.bbox_y_pct or 0.0 for item in group.children), default=0.0),
    ))
    return groups


def _inside(observation: FrontObservation, boundary: FrontObservation) -> bool:
    if not boundary.bbox_w_pct or boundary.bbox_w_pct <= 0:
        return False
    if boundary.bbox_x_pct > observation.bbox_x_pct:
        return False
    if boundary.x1 < observation.x1 - 0.5:
        return False
    if (
        boundary.bbox_y_pct is not None
        and boundary.bbox_h_pct is not None
        and observation.bbox_y_pct is not None
        and observation.bbox_h_pct is not None
    ):
        if boundary.bbox_y_pct > observation.bbox_y_pct + 0.5:
            return False
        if boundary.y1 is not None and boundary.y1 < (observation.y1 or 0.0) - 0.5:
            return False
    return True


def build_observations_from_raw(raw: dict[str, Any]) -> tuple[list[FrontObservation], dict[str, Any]]:
    """Публичная обёртка для тестов и конвейера."""
    return observations_from_raw(raw)


def group_raw_observation(
    raw: dict[str, Any],
    *,
    explained_merges: list[dict[str, Any]] | None = None,
) -> tuple[list[CarcassGroup], dict[str, Any]]:
    """Разобрать сырой JSON и вернуть корпуса + учёт прохождения объектов."""
    observations, meta = observations_from_raw(raw)
    accounting = meta["accounting"]
    groups = group_observations(
        observations,
        explicit_carcasses=meta["explicit_carcasses"],
        confirmed_carcasses=_confirmed_carcasses(raw),
        explained_merges=explained_merges,
    )
    child_count = sum(len(group.children) for group in groups)
    accounted = child_count + accounting["explicit_carcasses"]
    accounting = {
        **accounting,
        "grouped_observations": child_count,
        "carcasses": len(groups),
        "unaccounted": accounting["raw_facades"] - accounted,
        "lost_after_grouping": len(observations) - child_count,
        "groups": [
            {
                "zone": group.zone,
                "type": group.module_type_hint,
                "bbox_pct": group.bbox_dict(),
                "children": len(group.children),
                "doors": group.door_count,
                "drawers": group.drawer_count,
                "niches": group.niche_count,
                "appliances": group.appliance_count,
                "panels": group.panel_count,
            }
            for group in groups
        ],
    }
    return groups, accounting


__all__ = [
    "CARCASS_KINDS",
    "CHILD_KINDS",
    "DOOR_KINDS",
    "CarcassGroup",
    "FrontObservation",
    "build_observations_from_raw",
    "group_observations",
    "group_raw_observation",
    "observations_from_raw",
]
