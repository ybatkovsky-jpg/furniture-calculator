"""Версионированная типизированная схема проекта/помещения/модуля (P1).

Зачем: до этой схемы модуль был «мешком ключей». Разные интерфейсы
(распознавание, ручной ввод, веб-редактор, Excel) понимали одни и те же поля
по-разному, а лишние ключи молча терялись при пересчёте. Здесь:

* `ModuleSpec` — типизированное описание модуля с валидацией размеров;
* `provenance` — для каждого поля: источник (`vision`/`ocr`/`manager`/
  `catalog`/`default`), уверенность и страница;
* `to_legacy_dict()` / `module_spec_from_dict()` — мост к расчётному движку,
  который продолжает работать со словарями;
* версия схемы `SCHEMA_VERSION` фиксируется в каждом модуле и в снимке сметы.

Схема не выдумывает значения: отсутствующее поле остаётся отсутствующим,
источник по умолчанию — `default` только для действительно заданных значений.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = "1.0"

MODULE_TYPES = {
    "lower_base",
    "upper_base",
    "penal",
    "wardrobe",
    "table",
    "counter",
    "open_unit",
    "shelf_unit",
    "column",
    "tumbler",
    "corner",
}
FACADE_TYPES = {"doors", "glass", "sliding", "lift", "none"}
DOOR_SYSTEMS = {"hinged", "sliding"}
HANDLE_MODES = {"handles", "gola", "push", "lift"}
FIELD_SOURCES = {"vision", "ocr", "manager", "catalog", "default", "import"}
EDGE_SIDES = {"front", "back", "left", "right", "top", "bottom"}


class ModuleSchemaError(ValueError):
    """Недопустимое значение модуля. Текст показывается менеджеру."""


@dataclass(frozen=True)
class Provenance:
    """Происхождение значения поля."""

    source: str = "manager"
    confidence: float = 1.0
    page: int | None = None
    note: str = ""

    def __post_init__(self) -> None:
        if self.source not in FIELD_SOURCES:
            raise ModuleSchemaError(f"Неизвестный источник значения: {self.source!r}")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ModuleSchemaError("Уверенность должна быть в диапазоне 0…1")

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "confidence": round(float(self.confidence), 3),
            "page": self.page,
            "note": self.note,
        }


@dataclass(frozen=True)
class ModuleSpec:
    """Типизированный модуль мебели."""

    id: str
    type: str
    width_mm: int
    depth_mm: int
    height_mm: int
    quantity: int = 1
    facades: Mapping[str, Any] = field(default_factory=dict)
    drawers: Mapping[str, Any] = field(default_factory=dict)
    shelves: int = 0
    partitions: int = 0
    has_plinth: bool = False
    plinth_height_mm: int = 100
    has_glass: bool = False
    is_corner: bool = False
    door_system: str | None = None
    handle_mode: str | None = None
    material: str | None = None
    decor: str | None = None
    grain_direction: str | None = None
    edge_sides: Mapping[str, float] = field(default_factory=dict)
    hinge_type: str | None = None
    countertop: bool = False
    mirror: bool = False
    drawer_boxes: bool = False
    options: Mapping[str, bool] = field(default_factory=dict)
    bbox: Mapping[str, Any] | None = None
    page_id: str | None = None
    projection_id: str | None = None
    physical_object_id: str | None = None
    element_kind: str = "carcass"
    parent_id: str | None = None
    confidence: float | None = None
    template_key: str | None = None
    construction: Mapping[str, Any] = field(default_factory=dict)
    assumptions: tuple[str, ...] = ()
    provenance: Mapping[str, Provenance] = field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.type not in MODULE_TYPES:
            raise ModuleSchemaError(f"неизвестный тип «{self.type}»")
        if int(self.width_mm) <= 0 or int(self.height_mm) <= 0:
            raise ModuleSchemaError("ширина и высота должны быть больше нуля")
        if int(self.depth_mm) < 0:
            raise ModuleSchemaError("глубина не может быть отрицательной")
        if not 1 <= int(self.quantity) <= 99:
            raise ModuleSchemaError("количество должно быть от 1 до 99")
        if self.width_mm > 6000 or self.height_mm > 3500:
            raise ModuleSchemaError(
                f"размеры выглядят нереально ({self.width_mm}×{self.height_mm})"
            )
        if not 0 <= int(self.shelves) <= 20 or not 0 <= int(self.partitions) <= 20:
            raise ModuleSchemaError("проверьте число полок/перегородок")
        facade_type = str(self.facades.get("type") or "doors")
        if facade_type not in FACADE_TYPES:
            raise ModuleSchemaError(f"неизвестный тип фасада «{facade_type}»")
        if self.door_system not in {None, *DOOR_SYSTEMS}:
            raise ModuleSchemaError(f"неизвестная система дверей «{self.door_system}»")
        if self.handle_mode not in {None, *HANDLE_MODES}:
            raise ModuleSchemaError(f"неизвестный способ открывания «{self.handle_mode}»")
        unknown_sides = set(self.edge_sides) - EDGE_SIDES
        if unknown_sides:
            raise ModuleSchemaError(
                f"неизвестные торцы для кромки: {', '.join(sorted(unknown_sides))}"
            )

    @property
    def facade_count(self) -> int:
        return max(0, int(self.facades.get("count") or 0))

    @property
    def drawer_count(self) -> int:
        return max(0, int(self.drawers.get("count") or 0))

    def provenance_of(self, name: str) -> Provenance:
        return self.provenance.get(name) or Provenance(source="default", confidence=1.0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "type": self.type,
            "width_mm": self.width_mm,
            "depth_mm": self.depth_mm,
            "height_mm": self.height_mm,
            "quantity": self.quantity,
            "facades": dict(self.facades),
            "drawers": dict(self.drawers),
            "shelves": self.shelves,
            "partitions": self.partitions,
            "has_plinth": self.has_plinth,
            "plinth_height_mm": self.plinth_height_mm,
            "has_glass": self.has_glass,
            "is_corner": self.is_corner,
            "door_system": self.door_system,
            "handle_mode": self.handle_mode,
            "material": self.material,
            "decor": self.decor,
            "grain_direction": self.grain_direction,
            "edge_sides": dict(self.edge_sides),
            "hinge_type": self.hinge_type,
            "countertop": self.countertop,
            "mirror": self.mirror,
            "drawer_boxes": self.drawer_boxes,
            "options": dict(self.options),
            "provenance": {
                name: value.as_dict() for name, value in self.provenance.items()
            },
        }

    def to_legacy_dict(self) -> dict[str, Any]:
        """Словарь для расчётного движка + метаданные схемы.

        Ключи `width/depth/height` — то, что ждёт `calculate_full_cost`;
        `_schema` движок игнорирует, но веб/БД сохраняют провенанс.
        """
        legacy: dict[str, Any] = {
            "type": self.type,
            "width": self.width_mm,
            "depth": self.depth_mm,
            "height": self.height_mm,
            "quantity": self.quantity,
            "facades": dict(self.facades),
            "drawers": dict(self.drawers),
            "shelves": self.shelves,
            "partitions": self.partitions,
            "has_plinth": self.has_plinth,
            "plinth_height": self.plinth_height_mm,
            "has_glass": self.has_glass,
            "is_corner": self.is_corner,
            "countertop": self.countertop,
            "mirror": self.mirror,
            "drawer_boxes": self.drawer_boxes,
            "bbox": dict(self.bbox) if self.bbox else None,
            "page_id": self.page_id,
            "projection_id": self.projection_id,
            "physical_object_id": self.physical_object_id,
            "element_kind": self.element_kind,
            "parent_id": self.parent_id,
            "confidence": self.confidence,
            "template_key": self.template_key,
            "construction": dict(self.construction),
            "assumptions": list(self.assumptions),
            "_schema": {
                "version": self.schema_version,
                "id": self.id or None,
                "material": self.material,
                "decor": self.decor,
                "grain_direction": self.grain_direction,
                "edge_sides": dict(self.edge_sides),
                "hinge_type": self.hinge_type,
                "options": dict(self.options),
                "provenance": {
                    name: value.as_dict() for name, value in self.provenance.items()
                },
            },
        }
        if self.door_system:
            legacy["door_system"] = self.door_system
        if self.handle_mode:
            legacy["handle_mode"] = self.handle_mode
        return legacy


def _as_int(value: Any, default: int = 0) -> int:
    """Целое из числа или строки («600», «600.0», «600 мм»)."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    text = str(value).strip().replace(",", ".")
    digits = "".join(ch for ch in text if ch.isdigit() or ch in ".-")
    try:
        return int(float(digits)) if digits else default
    except (TypeError, ValueError):
        return default


def module_spec_from_dict(
    raw: Mapping[str, Any],
    *,
    index: int = 1,
    source: str = "manager",
    confidence: float = 1.0,
    page: int | None = None,
) -> ModuleSpec:
    """Собрать и провалидировать модуль из «старого» словаря.

    Ошибки формулируются так, чтобы их можно было показать менеджеру.
    """
    if not isinstance(raw, Mapping):
        raise ModuleSchemaError(f"Модуль #{index}: неверный формат")
    schema_meta = raw.get("_schema")
    if not isinstance(schema_meta, Mapping):
        schema_meta = {}
    try:
        width = _as_int(raw.get("width", raw.get("width_mm")))
        depth = _as_int(raw.get("depth", raw.get("depth_mm")))
        height = _as_int(raw.get("height", raw.get("height_mm")))
        quantity = _as_int(raw.get("quantity"), 1)
        shelves = _as_int(raw.get("shelves"))
        partitions = _as_int(raw.get("partitions"))
        plinth_height = _as_int(raw.get("plinth_height"), 100)
        facades_raw = raw.get("facades") if isinstance(raw.get("facades"), Mapping) else {}
        drawers_raw = raw.get("drawers") if isinstance(raw.get("drawers"), Mapping) else {}
        doors = _as_int(facades_raw.get("count"))
        drawers = _as_int(drawers_raw.get("count"))
    except (TypeError, ValueError) as exc:
        raise ModuleSchemaError(f"Модуль #{index}: размеры должны быть числами") from exc

    if width <= 0 or height <= 0:
        raise ModuleSchemaError(
            f"Модуль #{index}: ширина и высота должны быть больше нуля"
        )
    if depth < 0:
        raise ModuleSchemaError(
            f"Модуль #{index}: глубина не может быть отрицательной"
        )
    if quantity < 1 or doors < 0 or drawers < 0:
        raise ModuleSchemaError(
            f"Модуль #{index}: проверьте количество, двери и ящики"
        )

    facades: dict[str, Any] = {
        "count": doors,
        "type": str(facades_raw.get("type") or "doors"),
    }
    if facades_raw.get("material"):
        facades["material"] = str(facades_raw["material"])[:60]
    drawers_dict: dict[str, Any] = {"count": drawers}
    if drawers_raw.get("type"):
        drawers_dict["type"] = str(drawers_raw["type"])[:40]

    edge_sides_raw = raw.get("edge_sides") or schema_meta.get("edge_sides") or {}
    edge_sides: dict[str, float] = {}
    if isinstance(edge_sides_raw, Mapping):
        for side, thickness in edge_sides_raw.items():
            try:
                edge_sides[str(side)] = round(float(thickness), 2)
            except (TypeError, ValueError) as exc:
                raise ModuleSchemaError(
                    f"Модуль #{index}: толщина кромки должна быть числом"
                ) from exc

    options_raw = raw.get("options") or schema_meta.get("options") or {}
    options = {
        str(key): bool(value)
        for key, value in (options_raw.items() if isinstance(options_raw, Mapping) else ())
    }

    provenance: dict[str, Provenance] = {}
    raw_provenance = raw.get("provenance") or schema_meta.get("provenance") or {}
    if isinstance(raw_provenance, Mapping):
        for name, item in raw_provenance.items():
            if isinstance(item, Mapping):
                try:
                    provenance[str(name)] = Provenance(
                        source=str(item.get("source") or source),
                        confidence=float(item.get("confidence", confidence)),
                        page=item.get("page"),
                        note=str(item.get("note") or ""),
                    )
                except (TypeError, ValueError, ModuleSchemaError):
                    continue
    if not provenance:
        for name in ("width", "depth", "height", "facades", "drawers", "shelves"):
            provenance[name] = Provenance(
                source=source, confidence=confidence, page=page
            )

    return ModuleSpec(
        id=str(raw.get("id") or raw.get("module_id") or ""),
        type=str(raw.get("type") or "lower_base"),
        width_mm=width,
        depth_mm=depth,
        height_mm=height,
        quantity=quantity,
        facades=facades,
        drawers=drawers_dict,
        shelves=shelves,
        partitions=partitions,
        has_plinth=bool(raw.get("has_plinth")),
        plinth_height_mm=plinth_height,
        has_glass=bool(raw.get("has_glass")),
        is_corner=bool(raw.get("is_corner")),
        door_system=(str(raw["door_system"]).lower() if raw.get("door_system") else None),
        handle_mode=(str(raw["handle_mode"]).lower() if raw.get("handle_mode") else None),
        material=(
            str(raw.get("material") or schema_meta.get("material"))[:80]
            if (raw.get("material") or schema_meta.get("material"))
            else None
        ),
        decor=(
            str(raw.get("decor") or schema_meta.get("decor"))[:80]
            if (raw.get("decor") or schema_meta.get("decor"))
            else None
        ),
        grain_direction=(
            str(raw.get("grain_direction") or schema_meta.get("grain_direction"))
            if (raw.get("grain_direction") or schema_meta.get("grain_direction"))
            else None
        ),
        edge_sides=edge_sides,
        hinge_type=(
            str(raw.get("hinge_type") or schema_meta.get("hinge_type"))[:80]
            if (raw.get("hinge_type") or schema_meta.get("hinge_type"))
            else None
        ),
        countertop=bool(raw.get("countertop")),
        mirror=bool(raw.get("mirror")),
        drawer_boxes=bool(raw.get("drawer_boxes")),
        options=options,
        bbox=(dict(raw["bbox"]) if isinstance(raw.get("bbox"), Mapping) else None),
        page_id=(str(raw["page_id"]) if raw.get("page_id") else None),
        projection_id=(
            str(raw["projection_id"]) if raw.get("projection_id") else None
        ),
        physical_object_id=(
            str(raw["physical_object_id"])
            if raw.get("physical_object_id")
            else None
        ),
        element_kind=str(raw.get("element_kind") or "carcass"),
        parent_id=(str(raw["parent_id"]) if raw.get("parent_id") else None),
        confidence=(
            float(raw["confidence"]) if raw.get("confidence") is not None else None
        ),
        template_key=(str(raw["template_key"]) if raw.get("template_key") else None),
        construction=(
            dict(raw["construction"])
            if isinstance(raw.get("construction"), Mapping)
            else {}
        ),
        assumptions=tuple(str(item) for item in (raw.get("assumptions") or ())),
        provenance=provenance,
    )


@dataclass(frozen=True)
class ProjectSpec:
    """Проект: помещение + модули одной версии схемы."""

    project_id: str
    room: str = ""
    modules: tuple[ModuleSpec, ...] = ()
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not self.modules:
            raise ModuleSchemaError("Состав пустой — добавьте хотя бы один модуль")

    def to_legacy_modules(self) -> list[dict[str, Any]]:
        return [module.to_legacy_dict() for module in self.modules]

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "project_id": self.project_id,
            "room": self.room,
            "modules": [module.as_dict() for module in self.modules],
        }


def project_spec_from_modules(
    modules: Iterable[Mapping[str, Any]],
    *,
    project_id: str = "",
    room: str = "",
    source: str = "manager",
    confidence: float = 1.0,
) -> ProjectSpec:
    specs = tuple(
        module_spec_from_dict(module, index=index, source=source, confidence=confidence)
        for index, module in enumerate(modules, start=1)
    )
    return ProjectSpec(project_id=project_id, room=room, modules=specs)
