"""Каталог вариантов КП: атрибуты, совместимость и артикулы.

Зачем отдельный модуль
----------------------
`kp_variants` выбирал материалы «по правилу, а если правила нет — по доле
ценового диапазона». Во-первых, это выбор цены, а не материала: самая дорогая
«ЛДСП» в прайсе оказывалась стеновой панелью 600×4200×8. Во-вторых, в снимок
варианта попадали только название и цена, поэтому нельзя было доказать, какой
именно артикул закуплен.

Здесь:
* один загрузчик каталога (`load_catalog`) — тот же путь к прайсу, что у сметы;
* разбор атрибутов из названия/колонок: толщина, формат листа, ширина кромки,
  декор, назначение;
* жёсткие проверки совместимости (единица, толщина, назначение) и отдельно
  предупреждения о неизвестных атрибутах — неизвестное не равно «подходит»;
* выбор по правилу ступени; при неоднозначности — по атрибутам, а не по цене;
* артикул позиции (`sku`/`internal_id`/ID прайса) для снимка комплектации.

Модуль не меняет цены и не создаёт второй калькулятор.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.domain.catalog import SHEET_FORMATS
from app.services.price_source import open_readonly, table_columns

# Роли комплектации. Ключи совпадают с `kp_variants.CATEGORIES`.
ROLE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "ldsp": ("ЛДСП",),
    "edge": ("Кромка",),
    "facades": ("Фасады", "МДФ плиты", "МДФ", "ЭФТРИ ПВХ", "Алюминиевый фасад"),
    "hinges": ("Петли",),
    "drawers": ("Ящики",),
    "handles": ("Ручки",),
}

# Что не может быть материалом корпуса/фасада варианта: это не «дорогая ЛДСП»,
# а другой продукт с другой единицей и назначением.
PURPOSE_EXCLUDE: dict[str, tuple[str, ...]] = {
    "ldsp": (
        "стеновая",
        "панель ",
        "столешниц",
        "подоконник",
        "фасад",
        "дверь",
        "цокол",
    ),
    "facades": ("стеновая", "столешниц", "кромк", "подоконник"),
    "edge": ("фасад", "столешниц"),
    "hinges": ("холодильник",),
    "drawers": ("холодильник",),
}

_UNIT_ALIASES = {
    "м²": "м²",
    "м2": "м²",
    "кв.м": "м²",
    "кв.м.": "м²",
    "м": "м",
    "м.п.": "м",
    "м.п": "м",
    "пог.м": "м",
    "пог.м.": "м",
    "шт": "шт",
    "штук": "шт",
    "шт.": "шт",
    "лист": "лист",
    "листов": "лист",
    "лст": "лист",
    "комплект": "комплект",
    "компл": "комплект",
    "кг": "кг",
}

_DECOR_TOKENS = (
    "глянец",
    "матовый",
    "матовая",
    "металлик",
    "текстура",
    "текстуры",
    "однотон",
    "белый",
    "белая",
    "серый",
    "серая",
    "дерево",
)

_THICKNESS_MM_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(?:/\s*(\d+(?:[.,]\d+)?))?\s*мм", re.IGNORECASE
)
_EDGE_SIZE_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*[*xх×]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE
)
_SHEET_FORMAT_RE = re.compile(r"(\d{3,4})\s*[*xх×]\s*(\d{3,4})", re.IGNORECASE)

HARDWARE_UNITS = {"шт", "комплект"}


def normalize_unit(unit: str | None) -> str:
    text = str(unit or "").strip().lower().replace(" ", "")
    return _UNIT_ALIASES.get(text, text)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _text(value: Any) -> str:
    return str(value or "").strip().casefold()


def _field(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    # sqlite3.Row поддерживает доступ по имени, но не является Mapping.
    try:
        return row[key]
    except (TypeError, KeyError, IndexError):
        pass
    return getattr(row, key, default)


def parse_thickness_mm(name: str) -> tuple[float, ...]:
    """Толщины из названия: «18мм», «0,4 мм», «10/16 мм» → (10.0, 16.0)."""
    values: list[float] = []
    for match in _THICKNESS_MM_RE.finditer(name or ""):
        for group in match.groups():
            if group:
                number = _number(group)
                if number is not None:
                    values.append(number)
    return tuple(values)


def parse_edge_size(name: str) -> tuple[float | None, float | None]:
    """Размер кромки из названия «0,4*19», «2*35» → (толщина, ширина)."""
    match = _EDGE_SIZE_RE.search(name or "")
    if not match:
        return None, None
    return _number(match.group(1)), _number(match.group(2))


def parse_sheet_format_mm(name: str) -> tuple[int, int] | None:
    """Формат листа из названия «4200*600» → (4200, 600)."""
    match = _SHEET_FORMAT_RE.search(name or "")
    if not match:
        return None
    width, height = int(match.group(1)), int(match.group(2))
    return (max(width, height), min(width, height))


def parse_decor(name: str) -> str:
    text = _text(name)
    found = [token for token in _DECOR_TOKENS if token in text]
    return found[0] if found else ""


@dataclass(frozen=True)
class CatalogEntry:
    """Позиция прайса с разобранными атрибутами."""

    id: int
    name: str
    category: str
    subcategory: str
    brand: str
    price: float
    unit: str
    thickness_mm: float | None
    sheet_format_mm: tuple[int, int] | None
    edge_size_mm: tuple[float | None, float | None]
    decor: str
    sku: str
    internal_id: str
    manufacturer_sku: str
    confirmation_status: str
    metadata: dict[str, Any] = field(default_factory=dict)
    price_source: str = ""
    price_date: str = ""
    updated_at: str = ""
    unit_conversion: float | None = None
    purchase_unit: str = ""
    calculation_unit: str = ""
    supplier_sku: str = ""
    grain_direction: str | None = None
    is_active: int = 1
    requires_manual_price: int = 0

    @property
    def text(self) -> str:
        return " ".join(
            filter(None, (self.name, self.category, self.subcategory, self.brand))
        ).casefold()

    @property
    def article(self) -> str:
        """Артикул: SKU, иначе внутренний код, иначе ID позиции прайса."""
        return self.sku or self.internal_id or f"ID-{self.id}"

    @property
    def article_status(self) -> str:
        if self.sku:
            return "sku"
        if self.internal_id:
            return "internal_id"
        return "price_item_id_only"

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "subcategory": self.subcategory,
            "brand": self.brand,
            "price": self.price,
            "unit": self.unit,
            # Псевдонимы колонок прайса: старые вызывающие читают их напрямую.
            "unit_price": self.price,
            "price_unit": self.unit,
            "thickness_mm": self.thickness_mm,
            "sheet_format_mm": list(self.sheet_format_mm) if self.sheet_format_mm else None,
            "edge_size_mm": list(self.edge_size_mm)
            if self.edge_size_mm != (None, None)
            else None,
            "decor": self.decor,
            "sku": self.sku,
            "internal_id": self.internal_id,
            "manufacturer_sku": self.manufacturer_sku,
            "article": self.article,
            "article_status": self.article_status,
            "confirmation_status": self.confirmation_status,
            "price_source": self.price_source,
            "price_date": self.price_date,
            "updated_at": self.updated_at,
            "unit_conversion": self.unit_conversion,
            "purchase_unit": self.purchase_unit,
            "calculation_unit": self.calculation_unit,
            "supplier_sku": self.supplier_sku,
            "grain_direction": self.grain_direction,
            "is_active": self.is_active,
            "requires_manual_price": self.requires_manual_price,
        }


def _make_entry(row: Any, role: str) -> CatalogEntry:
    name = str(_field(row, "name", "") or "")
    category = str(_field(row, "category", "") or "")
    brand = str(_field(row, "brand", "") or "")
    thickness = _number(_field(row, "thickness_mm"))
    sheet_width = _number(_field(row, "sheet_width_mm"))
    sheet_height = _number(_field(row, "sheet_height_mm"))
    sheet_format: tuple[int, int] | None = None
    if sheet_width and sheet_height:
        sheet_format = (int(max(sheet_width, sheet_height)), int(min(sheet_width, sheet_height)))
    edge_thickness, edge_width = parse_edge_size(name)
    metadata = _field(row, "metadata_json") or {}
    if isinstance(metadata, str):
        metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    if role == "edge" and edge_width is None:
        edge_width = _number(metadata.get("width_mm"))
    if thickness is None:
        thickness = edge_thickness if role == "edge" else None
    if thickness is None:
        parsed = parse_thickness_mm(name)
        if parsed:
            # «10/16 мм» — это одна плита с фрезеровкой: номинальная толщина
            # фасада 16 мм, а не 10. Берём наибольшее значение пары.
            thickness = max(parsed)
    if sheet_format is None:
        parsed_format = parse_sheet_format_mm(name)
        if parsed_format:
            sheet_format = parsed_format
    if sheet_format is None and role == "ldsp":
        branded = SHEET_FORMATS.get(brand.upper())
        if branded:
            sheet_format = (int(max(branded)), int(min(branded)))
    return CatalogEntry(
        id=int(_field(row, "id", 0) or 0),
        name=name,
        category=category,
        subcategory=str(_field(row, "subcategory", "") or ""),
        brand=brand,
        price=float(_field(row, "unit_price", 0) or 0),
        unit=normalize_unit(_field(row, "price_unit")),
        thickness_mm=thickness,
        sheet_format_mm=sheet_format,
        edge_size_mm=(edge_thickness, edge_width),
        decor=parse_decor(name),
        sku=str(_field(row, "sku", "") or ""),
        internal_id=str(_field(row, "internal_id", "") or ""),
        manufacturer_sku=str(_field(row, "manufacturer_sku", "") or ""),
        confirmation_status=str(_field(row, "confirmation_status", "") or ""),
        metadata=metadata,
        price_source=str(_field(row, "price_source", "") or ""),
        price_date=str(_field(row, "price_date", "") or ""),
        updated_at=str(_field(row, "updated_at", "") or ""),
        unit_conversion=_number(_field(row, "unit_conversion")),
        purchase_unit=str(_field(row, "purchase_unit", "") or ""),
        calculation_unit=str(_field(row, "calculation_unit", "") or ""),
        supplier_sku=str(_field(row, "supplier_sku", "") or ""),
        grain_direction=(
            str(_field(row, "grain_direction"))
            if _field(row, "grain_direction") is not None
            else None
        ),
        is_active=int(_field(row, "is_active", 1) if _field(row, "is_active") is not None else 1),
        requires_manual_price=int(
            _field(row, "requires_manual_price", 0)
            if _field(row, "requires_manual_price") is not None
            else 0
        ),
    )


def load_catalog(db_path: str | Path | None = None) -> dict[str, list[dict]]:
    """Активные позиции прайса по ролям комплектации.

    Единственный читатель прайса для вариантов КП. Порядок — по названию и ID,
    а не по цене: цена не должна задавать порядок выбора.
    """
    connection = open_readonly(db_path)
    try:
        columns = table_columns(connection, "price_items")
        base_columns = [
            "id",
            "name",
            "category",
            "unit_price",
            "price_unit",
        ]
        optional = [
            "subcategory",
            "brand",
            "thickness_mm",
            "sheet_width_mm",
            "sheet_height_mm",
            "sku",
            "internal_id",
            "manufacturer_sku",
            "confirmation_status",
            "metadata_json",
            "requires_manual_price",
            "price_source",
            "price_date",
            "updated_at",
            "unit_conversion",
            "purchase_unit",
            "calculation_unit",
            "supplier_sku",
            "grain_direction",
        ]
        select_columns = base_columns + [c for c in optional if c in columns]
        manual_filter = "and coalesce(requires_manual_price, 0) = 0" if "requires_manual_price" in columns else ""
        catalog: dict[str, list[dict]] = {}
        for role, categories in ROLE_CATEGORIES.items():
            placeholders = ",".join("?" for _ in categories)
            rows = connection.execute(
                f"select {', '.join(select_columns)} from price_items "
                f"where is_active=1 and unit_price is not null and unit_price > 0 "
                f"{manual_filter} and category in ({placeholders}) "
                f"order by name, id",
                categories,
            ).fetchall()
            entries = []
            for row in rows:
                entry = _make_entry(row, role)
                if entry.price <= 0:
                    continue
                if any(token in entry.text for token in PURPOSE_EXCLUDE.get(role, ())):
                    continue
                if role == "facades" and entry.unit != "м²":
                    continue
                entries.append(entry.as_dict())
            catalog[role] = entries
        return catalog
    finally:
        connection.close()


def canonical_entries(rows: Iterable[Any], role: str) -> list[CatalogEntry]:
    """Привести переданный каталог (dict/ORM/тестовый) к атрибутам."""
    entries: list[CatalogEntry] = []
    for row in rows:
        entry = _make_entry(row, role)
        if entry.price > 0:
            entries.append(entry)
    return entries


@dataclass(frozen=True)
class Rule:
    """Правило ступени: обязательные, запрещённые и приоритетные подстроки."""

    require: tuple[str, ...] = ()
    prefer: tuple[str, ...] = ()
    forbid: tuple[str, ...] = ()

    def accepts(self, text: str) -> bool:
        if any(token not in text for token in self.require):
            return False
        return not any(token in text for token in self.forbid)

    def priority(self, text: str) -> int:
        for index, token in enumerate(self.prefer):
            if token in text:
                return index
        return len(self.prefer)


@dataclass(frozen=True)
class Requirements:
    """Требования к комплектации, выведенные из геометрии и назначения."""

    corpus_thickness_mm: float = 16.0
    facade_thickness_mm: float | None = None
    allowed_facade_thickness_mm: tuple[float, ...] = (10.0, 16.0, 18.0, 19.0)
    min_edge_width_mm: float = 16.0
    max_edge_thickness_mm: float = 2.5
    require_known_sheet_format: bool = False
    # Для БАЗИС-комплектаций корпус считается только по подтверждённой
    # 16-мм плите; общий подбор КП сохраняет прежний режим «assumed».
    require_known_corpus_thickness: bool = False


@dataclass(frozen=True)
class Selection:
    """Результат подбора: позиция, статус проверки и причины отказов."""

    entry: CatalogEntry | None
    compatibility: str = "missing"  # verified | assumed | unknown | mismatch | missing
    matched_by: str = ""
    warnings: tuple[str, ...] = ()
    rejected: tuple[dict[str, Any], ...] = ()

    def article(self, role: str) -> dict[str, Any] | None:
        if self.entry is None:
            return None
        data = self.entry.as_dict()
        return {"role": role, **data}


def _incompatibilities(
    entry: CatalogEntry, role: str, requirements: Requirements
) -> tuple[list[str], list[str]]:
    """Жёсткие несовместимости и предупреждения о неизвестных атрибутах."""
    hard: list[str] = []
    unknown: list[str] = []
    expected_unit = {
        "ldsp": "лист",
        "edge": "м",
        "facades": "м²",
        "hinges": "шт",
        "drawers": "шт",
        "handles": "шт",
    }[role]
    if entry.unit and entry.unit != expected_unit:
        hard.append(f"единица {entry.unit!r} вместо {expected_unit!r}")
    elif not entry.unit:
        unknown.append("единица измерения не задана")

    if role == "ldsp":
        if entry.thickness_mm is not None:
            if abs(entry.thickness_mm - requirements.corpus_thickness_mm) > 0.01:
                hard.append(
                    f"толщина {entry.thickness_mm:g} мм вместо "
                    f"{requirements.corpus_thickness_mm:g} мм"
                )
        elif requirements.require_known_corpus_thickness:
            hard.append(
                "толщина корпусной плиты не задана: нельзя смешивать цены "
                "16 и 32 мм"
            )
        else:
            unknown.append("толщина листа не задана")
        if entry.sheet_format_mm is None:
            (hard if requirements.require_known_sheet_format else unknown).append(
                "формат листа не задан"
            )
    elif role == "facades":
        if requirements.facade_thickness_mm is not None and entry.thickness_mm is not None:
            if abs(entry.thickness_mm - requirements.facade_thickness_mm) > 0.01:
                hard.append(
                    f"толщина фасада {entry.thickness_mm:g} мм вместо "
                    f"{requirements.facade_thickness_mm:g} мм"
                )
        elif entry.thickness_mm is None:
            unknown.append("толщина фасада не задана")
        elif entry.thickness_mm not in requirements.allowed_facade_thickness_mm:
            hard.append(f"толщина фасада {entry.thickness_mm:g} мм не поддерживается")
        if not entry.decor:
            unknown.append("декор не определён")
    elif role == "edge":
        thickness, width = entry.edge_size_mm
        if thickness is None:
            thickness = entry.thickness_mm
        if thickness is None:
            unknown.append("толщина кромки не задана")
        elif thickness > requirements.max_edge_thickness_mm:
            hard.append(f"толщина кромки {thickness:g} мм не кромочная")
        if width is None:
            unknown.append("ширина кромки не задана")
        elif width < requirements.min_edge_width_mm:
            hard.append(f"ширина кромки {width:g} мм меньше толщины плиты")
    elif (
        role in ("hinges", "drawers", "handles")
        and entry.unit
        and entry.unit not in HARDWARE_UNITS
    ):
        hard.append(f"единица {entry.unit!r} не штучная")

    if any(token in entry.text for token in PURPOSE_EXCLUDE.get(role, ())):
        hard.append("назначение позиции не подходит")
    if entry.confirmation_status and entry.confirmation_status not in ("confirmed", "legacy"):
        hard.append(f"статус цены {entry.confirmation_status!r}")
    return hard, unknown


def _attribute_score(entry: CatalogEntry, role: str) -> int:
    """Преимущество по атрибутам (не по цене) при равном правиле."""
    score = 0
    if role == "ldsp":
        score += 2 if entry.sheet_format_mm else 0
        score += 1 if entry.thickness_mm else 0
        score += 1 if entry.decor in ("однотон", "белый", "белая", "") else 0
    elif role == "edge":
        thickness, width = entry.edge_size_mm
        if thickness is None:
            thickness = entry.thickness_mm
        score += 2 if thickness is not None else 0
        score += 1 if width is not None else 0
        score += 1 if (width or 0) >= 19 else 0
    elif role == "facades":
        score += 2 if entry.thickness_mm else 0
        score += 1 if entry.decor else 0
    elif role == "drawers":
        score += 1 if "для низких фасадов" in entry.text else 0
        score += 1 if "стандарт" in entry.text else 0
    return score


def select_entry(
    rows: Iterable[Any],
    role: str,
    rule: Rule,
    requirements: Requirements,
) -> Selection:
    """Подобрать позицию по правилу и совместимости; цену не использовать."""
    entries = canonical_entries(rows, role)
    if not entries:
        return Selection(entry=None, compatibility="missing", warnings=("нет позиций",))

    rejected: list[dict[str, Any]] = []
    compatible: list[tuple[CatalogEntry, list[str]]] = []
    for entry in entries:
        hard, unknown = _incompatibilities(entry, role, requirements)
        if hard:
            rejected.append({"name": entry.name, "reasons": hard})
            continue
        compatible.append((entry, unknown))
    if not compatible:
        return Selection(
            entry=None,
            compatibility="mismatch",
            warnings=("все позиции несовместимы",),
            rejected=tuple(rejected),
        )

    matched = [(entry, unknown) for entry, unknown in compatible if rule.accepts(entry.text)]
    if not matched:
        return Selection(
            entry=None,
            compatibility="missing",
            warnings=("ни одна позиция не подошла под правило ступени",),
            rejected=tuple(rejected),
        )

    def rank(pair: tuple[CatalogEntry, list[str]]) -> tuple[int, int, int]:
        entry, _ = pair
        return (rule.priority(entry.text), -_attribute_score(entry, role), entry.id)

    entry, unknown = min(matched, key=rank)
    matched_by = next(
        (token for token in rule.prefer if token in entry.text),
        "require" if rule.require else "any",
    )
    warnings = list(unknown)
    if len(matched) > 1 and rule.priority(entry.text) == len(rule.prefer):
        warnings.append(
            f"под правило подошло {len(matched)} позиций, выбрана по атрибутам: {entry.name}"
        )
    if not entry.confirmation_status or entry.confirmation_status == "legacy":
        warnings.append("цена не подтверждена поставщиком (legacy)")
    if entry.article_status != "sku":
        warnings.append(f"артикул не SKU: {entry.article}")
    status = "assumed" if unknown else "verified"
    return Selection(
        entry=entry,
        compatibility=status,
        matched_by=matched_by,
        warnings=tuple(dict.fromkeys(warnings)),
        rejected=tuple(rejected),
    )


def catalog_roles() -> tuple[str, ...]:
    return tuple(ROLE_CATEGORIES)
