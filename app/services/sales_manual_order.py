"""Минимальный ручной ввод для sales-MVP и три расчётных варианта.

Интерфейс не создаёт второй расчётный движок: он преобразует форму в
модули sales_filling и вызывает существующий calculate_full_cost.
"""

from __future__ import annotations

import re
import sqlite3
from copy import deepcopy
from math import isfinite
from pathlib import Path
from typing import Any

from app.services.sales_drawer_selection import (
    apply_drawer_selections,
    select_drawer_systems,
)
from app.services.sales_estimate import (
    default_sales_selection,
    estimate_sales_kitchen,
)
from app.services.sales_filling import propose_kitchen_filling

TIERS = {
    "standard": {
        "label": "Стандарт",
        "description": (
            "Практичное решение: проверенные материалы и надёжная фурнитура "
            "без переплаты."
        ),
        "hinges": (("Петли",), ("HETTICH", "накладная")),
        "lift": (("Петли",), ("DTC", "Top Stay", "2 рычага")),
    },
    "premium": {
        "label": "Премиум",
        "description": (
            "Оптимальный выбор: износостойкие фасады и плавная фурнитура "
            "с доводчиками."
        ),
        "hinges": (("Петли",), ("Блюм", "накладная", "110")),
        "lift": (("Подъёмники",), ("HK-XS", "2 рычага", "с доводчиком")),
    },
    "vip": {
        "label": "VIP",
        "description": (
            "Максимальный уровень: премиальные фасады и фурнитура, "
            "расширенные возможности открывания."
        ),
        "hinges": (("Петли",), ("Блюм", "155")),
        "lift": (("Подъёмники",), ("HK top", "с доводчиком")),
    },
}

MATERIALS = {
    "lamarty_evogloss": {
        "label": "LAMARTY однотон + EVOGLOSS 18 мм",
        "ldsp": (("ЛДСП",), ("LAMARTY", "однотон")),
        "facades": (("МДФ плиты", "Фасады"), ("EVOGLOSS", "18")),
        "edge": (("Кромка",), ("EGGER", "0,8")),
    },
    "tomlesdrev_evogloss": {
        "label": "ТОМЛЕСДРЕВ белый + EVOGLOSS 18 мм",
        "ldsp": (("ЛДСП",), ("ТОМЛЕСДРЕВ",)),
        "facades": (("МДФ плиты", "Фасады"), ("EVOGLOSS", "18")),
        "edge": (("Кромка",), ("EGGER", "0,8")),
    },
    "tomlesdrev_ldsp": {
        "label": "ТОМЛЕСДРЕВ: корпус и фасады ЛДСП 16 мм",
        "ldsp": (("ЛДСП",), ("ТОМЛЕСДРЕВ",)),
        "facades": (("ЛДСП",), ("ТОМЛЕСДРЕВ",)),
        "edge": (("Кромка",), ("EGGER", "0,8")),
    },
    "lamarty_acrylic": {
        "label": "LAMARTY однотон + акриловые фасады",
        "ldsp": (("ЛДСП",), ("LAMARTY", "однотон")),
        "facades": (("Фасады",), ("АКРИЛОВЫЕ", "18", "МАТОВЫЙ")),
        "edge": (("Кромка",), ("EGGER", "0,8")),
    },
}

# Форматы листов — технологические характеристики, а не цены. Цены всегда
# берутся из активных строк прайса; если в строке прайса формат не заполнен,
# подставляем подтверждённый формат бренда.
MATERIAL_FORMATS = {
    "LAMARTY": (2800, 2070, 16),
    "ТОМЛЕСДРЕВ": (2800, 2070, 16),
    "EGGER": (2750, 1830, 16),
}
FACADE_SHEET_FORMAT = (2800, 1220)

MODULE_TYPE_TITLES = {
    "lower_base": "Нижняя база",
    "drawer_base": "База с ящиками",
    "upper_base": "Верхний шкаф",
    "upper_glass": "Верхний шкаф со стеклом",
    "penal": "Пенал / шкаф",
    "lower_sink": "Тумба под мойку",
    "lower_oven": "Тумба под духовку",
    "open": "Открытый модуль",
    "corner": "Угловой модуль",
    "tall_fridge": "Пенал под холодильник",
}

MATERIAL_ROLE_TITLES = {
    "ldsp": "Корпус",
    "facades": "Фасады",
    "edge": "Кромка",
}

PURPOSE_TITLES = {
    "documents": "Документы",
    "archives": "Архив",
    "household": "Хозяйственные принадлежности",
    "dishes": "Посуда",
    "cups": "Чашки и стаканы",
    "dry_goods": "Сухие продукты",
    "large_utensils": "Крупная утварь",
    "seasonal_storage": "Сезонное хранение",
    "hanging_long": "Длинная одежда",
    "hanging_short": "Короткая одежда",
    "shelves": "Полки",
    "display_storage": "Открытое хранение / витрина",
    "small_accessories": "Мелкие аксессуары",
    "general_storage": "Универсальное хранение",
    "appliance_space": "Место под технику",
    "sink_services": "Коммуникации мойки",
    "service_clearance": "Технологический зазор",
    "unknown": "Не определено",
}


def _price_rows() -> list[dict[str, Any]]:
    """Активные позиции действующего прайса (только чтение)."""
    from app.web import server

    path = Path(server.DB_PATH)
    if not path.is_file():
        return []
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select id, sku, name, category, brand, unit_price, price_unit, "
            "thickness_mm, sheet_width_mm, sheet_height_mm "
            "from price_items where is_active=1 and unit_price is not null "
            "and unit_price > 0 order by id"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _item_from_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "sku": row.get("sku") or "",
        "name": row.get("name") or "",
        "brand": row.get("brand"),
        "price": float(row.get("unit_price") or 0),
        "price_unit": row.get("price_unit") or "шт",
        "thickness_mm": row.get("thickness_mm"),
        "sheet_width_mm": row.get("sheet_width_mm"),
        "sheet_height_mm": row.get("sheet_height_mm"),
    }


def _find_price_item(
    categories: tuple[str, ...],
    name_terms: tuple[str, ...],
    *,
    unit: str | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Найти позицию прайса по категории и словам в названии."""
    source = rows if rows is not None else _price_rows()
    lowered = [term.casefold() for term in name_terms]
    allowed_categories = {category.casefold() for category in categories}
    for row in source:
        if str(row.get("category") or "").casefold() not in allowed_categories:
            continue
        name = str(row.get("name") or "").casefold()
        if any(term not in name for term in lowered):
            continue
        if unit and str(row.get("price_unit") or "").casefold() != unit.casefold():
            continue
        return _item_from_row(row)
    return None


def _with_material_formats(role: str, item: dict[str, Any] | None) -> dict[str, Any] | None:
    if not item:
        return None
    if role == "ldsp":
        brand = str(item.get("brand") or item.get("name") or "").upper()
        for key, (width, height, thickness) in MATERIAL_FORMATS.items():
            if key in brand:
                if not item.get("thickness_mm"):
                    item["thickness_mm"] = thickness
                if not item.get("sheet_width_mm"):
                    item["sheet_width_mm"] = width
                if not item.get("sheet_height_mm"):
                    item["sheet_height_mm"] = height
                break
        if not item.get("sheet_width_mm") or not item.get("sheet_height_mm"):
            item["sheet_width_mm"] = 2800
            item["sheet_height_mm"] = 2070
        if not item.get("thickness_mm"):
            item["thickness_mm"] = 16
    if role == "facades" and item.get("price_unit") == "лист":
        facade_name = f"{item.get('brand') or ''} {item.get('name') or ''}".upper()
        for key, (width, height, thickness) in MATERIAL_FORMATS.items():
            if key in facade_name:
                if not item.get("sheet_width_mm"):
                    item["sheet_width_mm"] = width
                if not item.get("sheet_height_mm"):
                    item["sheet_height_mm"] = height
                if not item.get("thickness_mm"):
                    item["thickness_mm"] = thickness
                break
        if not item.get("sheet_width_mm") or not item.get("sheet_height_mm"):
            item["sheet_width_mm"], item["sheet_height_mm"] = FACADE_SHEET_FORMAT
        # Однотонный ЛДСП-фасад можно поворачивать; текстуру не крутим.
        item.setdefault(
            "grain_locked",
            "ТЕКСТУР" in facade_name or "ДРЕВЕСН" in facade_name,
        )
    return item


def _hardware_item(
    spec: tuple[tuple[str, ...], tuple[str, ...]] | None,
    rows: list[dict[str, Any]],
    fallback: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if spec:
        item = _find_price_item(spec[0], spec[1], rows=rows)
        if item:
            return item
    return deepcopy(fallback) if fallback else None


def _normalized_name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").casefold()).strip()


def _current_hardware_catalog() -> dict[str, Any]:
    """Каталог фурнитуры с ценами, подтверждёнными текущим прайсом."""
    from app.services.sales_rules import load_hardware_catalog

    catalog = deepcopy(load_hardware_catalog())
    active = {row.get("id"): row for row in _price_rows()}
    for row in catalog.get("rows") or []:
        if not isinstance(row, dict):
            continue
        db_row = active.get(row.get("id"))
        same_name = (
            db_row is not None
            and _normalized_name(db_row.get("name"))
            == _normalized_name(row.get("name"))
        )
        if same_name:
            row["unit_price"] = float(db_row.get("unit_price") or 0)
            row["article"] = db_row.get("sku") or row.get("article") or ""
            row["unit"] = db_row.get("price_unit") or row.get("unit") or "шт"
            row["source"] = "data/furniture.db:price_items (read-only current)"
        else:
            row["unit_price"] = 0.0
            row["price_status"] = "not confirmed in current price list"
    return catalog

MODULE_TYPES = {
    "lower_base": "lower_base",
    "drawer_base": "drawer_base",
    "upper_base": "upper_base",
    "upper_glass": "upper_glass",
    "penal": "penal",
    "lower_sink": "lower_sink",
    "lower_oven": "lower_oven",
    "open": "open",
    "corner": "corner",
    "tall_fridge": "tall_fridge",
}

FRONT_KINDS = {"hinged", "lift", "drawer", "open", "appliance", "unknown", "panel"}
FRONT_ALIASES = {
    "door": "hinged",
    "glass": "hinged",
    "niche": "open",
    "panel": "panel",
}

ZONE_BY_ROOM = {
    "kitchen": "Кухня",
    "wardrobe": "Гардеробная",
    "bathroom": "Ванная",
    "storage": "Кабинет",
}


def _int(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label}: ожидается целое число")  # noqa: TRY004
    try:
        raw = float(value)
        if not isfinite(raw) or not raw.is_integer():
            raise ValueError("not integer")
        number = int(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: ожидается целое число") from exc
    if number < minimum or number > 100:
        raise ValueError(f"{label}: допустимо от {minimum} до 100")
    return number


def _positive(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label}: ожидается число")  # noqa: TRY004
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: ожидается число") from exc
    if not isfinite(number) or number <= 0 or number > 10000:
        raise ValueError(f"{label}: недопустимый размер")
    return number


def _overall_value(payload: dict[str, Any], key: str, default: Any = None) -> Any:
    overall = payload.get("overall")
    if isinstance(overall, dict) and key in overall and overall[key] is not None:
        return overall[key]
    if payload.get(key) is not None:
        return payload.get(key)
    return default


def _wish_handle_mode(payload: dict[str, Any]) -> str | None:
    text = str(payload.get("special_wishes") or "").casefold()
    if any(token in text for token in ("без ручек", "скрыт", "gola", "гола")):
        return "gola"
    if any(token in text for token in ("push", "пуш", "нажатие")):
        return "push"
    if any(token in text for token in ("подъем", "подъём", "лифт")):
        return "lift"
    return None


def generate_module_rows(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Собрать внешние модули из общих габаритов и количества корпусов.

    Пустые поля не выдумываются: если размер группы не задан, ширина
    распределяется из общего габарита; если нет и габарита — ошибка.
    Наполнение (полки, назначения) не задаётся, его предложит
    `propose_kitchen_filling` по технологическим правилам компании.
    """
    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    total_width = _overall_value(payload, "width")
    if total_width is not None:
        total_width = _positive(total_width, "общая ширина")
    total_height = _overall_value(payload, "height")
    if total_height is not None:
        total_height = _positive(total_height, "общая высота")
    general_depth = _overall_value(payload, "depth")
    if general_depth is not None:
        general_depth = _positive(general_depth, "глубина")
    wish_mode = _wish_handle_mode(payload)
    room_type = str(payload.get("room_type") or "kitchen")

    def group(
        prefix: str,
        *,
        count_key: str,
        width_key: str,
        height_key: str,
        depth_key: str,
        doors_key: str,
        drawers_key: str,
        shelves_key: str,
        type_key: str,
        default_type: str,
        default_height: float,
        default_depth: float,
        opening_key: str,
        zone: str,
    ) -> None:
        count = _int(_overall_value(payload, count_key, 0), count_key)
        if not count:
            return
        explicit_width = _overall_value(payload, width_key)
        if explicit_width is not None:
            width = _positive(explicit_width, width_key)
        elif total_width:
            width = round(total_width / count, 1)
        else:
            raise ValueError(
                f"{prefix}: укажите ширину модуля ({width_key}) или общую ширину"
            )
        explicit_height = _overall_value(payload, height_key)
        if explicit_height is not None:
            height = _positive(explicit_height, height_key)
        else:
            height = default_height
        explicit_depth = _overall_value(payload, depth_key)
        if explicit_depth is not None:
            depth = _positive(explicit_depth, depth_key)
        elif general_depth:
            depth = general_depth if general_depth <= 800 else default_depth
            if general_depth > 800:
                warnings.append(
                    f"{prefix}: общая глубина {general_depth:g} мм выглядит как "
                    f"габарит помещения; для корпуса принято {default_depth:g} мм"
                )
        else:
            depth = default_depth
        doors = _int(
            _overall_value(
                payload, doors_key, 0 if default_type == "open" else 1
            ),
            doors_key,
        )
        drawers = _int(_overall_value(payload, drawers_key, 0), drawers_key)
        opening = (
            _overall_value(payload, opening_key)
            or wish_mode
            or _overall_value(payload, "opening")
            or "hinged"
        )
        kind = str(_overall_value(payload, type_key) or default_type)
        explicit_shelves = _overall_value(payload, shelves_key)
        for _ in range(count):
            row: dict[str, Any] = {
                "type": kind,
                "width": width,
                "height": height,
                "depth": depth,
                "doors": doors,
                "drawers": drawers,
                "opening": str(opening),
                "zone": zone,
            }
            explicit_door_system = str(
                payload.get("door_system") or ""
            ).strip()
            if explicit_door_system in {"hinged", "sliding"}:
                row["door_system"] = explicit_door_system
            if drawers and doors:
                drawer_stack_height = _overall_value(
                    payload, "drawer_stack_height"
                )
                if drawer_stack_height is not None:
                    row["drawer_stack_height"] = drawer_stack_height
            if explicit_shelves is not None:
                row["shelves"] = explicit_shelves
            rows.append(row)

    lower_height = _overall_value(payload, "lower_height", 820)
    upper_height = _overall_value(payload, "upper_height", 720)
    penal_height = _overall_value(payload, "penal_height")
    if penal_height is None:
        penal_height = (
            total_height
            if total_height and room_type != "kitchen"
            else 2100
        )
    group(
        "нижние базы", count_key="lower_count", width_key="lower_width",
        height_key="lower_height", depth_key="lower_depth",
        doors_key="doors_lower", drawers_key="drawers_lower",
        shelves_key="shelves_lower", type_key="lower_type",
        default_type="lower_base", default_height=float(lower_height),
        default_depth=560.0, opening_key="opening_lower", zone="prep",
    )
    group(
        "верхние базы", count_key="upper_count", width_key="upper_width",
        height_key="upper_height", depth_key="upper_depth",
        doors_key="doors_upper", drawers_key="drawers_upper",
        shelves_key="shelves_upper", type_key="upper_type",
        default_type="upper_base", default_height=float(upper_height),
        default_depth=350.0, opening_key="opening_upper", zone="storage",
    )
    group(
        "пеналы", count_key="penal_count", width_key="penal_width",
        height_key="penal_height", depth_key="penal_depth",
        doors_key="doors_penal", drawers_key="drawers_penal",
        shelves_key="shelves_penal", type_key="penal_type",
        default_type="penal", default_height=float(penal_height),
        default_depth=560.0, opening_key="opening_penal", zone="storage",
    )
    group(
        "открытые модули", count_key="open_count", width_key="open_width",
        height_key="open_height", depth_key="open_depth",
        doors_key="doors_open", drawers_key="drawers_open",
        shelves_key="shelves_open", type_key="open_type",
        default_type="open", default_height=1800.0,
        default_depth=400.0, opening_key="opening_open", zone="storage",
    )
    return rows, warnings


def build_modules(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    modules, room_type, _warnings = _build_modules_with_meta(payload)
    return modules, room_type


def _explicit_fronts(
    raw_fronts: list[Any],
    module_id: str,
    row_opening: str,
) -> list[dict[str, Any]]:
    fronts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for position, raw in enumerate(raw_fronts, start=1):
        if not isinstance(raw, dict):
            raise ValueError(  # noqa: TRY004
                f"{module_id}: фасад должен быть объектом"
            )
        raw_kind = str(raw.get("kind") or raw.get("type") or "hinged").lower()
        kind = FRONT_ALIASES.get(raw_kind, raw_kind)
        if kind not in FRONT_KINDS:
            raise ValueError(f"{module_id}: неизвестный тип фасада: {raw_kind}")
        front = deepcopy(raw)
        front_id = str(raw.get("id") or f"{module_id}_f{position}")
        if front_id in seen:
            raise ValueError(f"{module_id}: повтор фасада: {front_id}")
        seen.add(front_id)
        front["id"] = front_id
        front["kind"] = kind
        if raw_kind == "glass" and not front.get("material"):
            front["material"] = "glass"
        for key in ("width_mm", "height_mm"):
            value = raw.get(key)
            if value is not None:
                number = _positive(value, f"{module_id}: размер фасада")
                front[key] = round(number, 1)
            else:
                front.pop(key, None)
                if kind in {"hinged", "lift", "drawer"}:
                    raise ValueError(
                        f"{module_id}: у фасада {front_id} не указан {key}"
                    )
        front_opening = str(
            raw.get("opening") or row_opening or "hinged"
        ).lower()
        if front_opening not in {"hinged", "gola", "push", "lift"}:
            raise ValueError(
                f"{module_id}: неизвестный способ открывания: {front_opening}"
            )
        if kind == "hinged" and front_opening == "lift":
            front["kind"] = "lift"
        front["opening"] = front_opening
        fronts.append(front)
    return fronts


def _build_modules_with_meta(
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]], str, list[str]]:
    room_type = str(payload.get("room_type") or "kitchen")
    if room_type not in ZONE_BY_ROOM:
        raise ValueError("неизвестный тип помещения")
    rows = payload.get("modules")
    if not isinstance(rows, list) or not rows:
        rows, warnings = generate_module_rows(payload)
        if not rows:
            raise ValueError("добавьте хотя бы один модуль или общие габариты")
    else:
        warnings = []
    if len(rows) > 100:
        raise ValueError("допустимо до 100 модулей за один расчёт")
    modules = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise TypeError("модуль должен быть объектом")
        kind = str(row.get("type") or "lower_base")
        if kind not in MODULE_TYPES:
            raise ValueError(f"неизвестный тип модуля: {kind}")
        width = _positive(row.get("width"), "ширина")
        height = _positive(row.get("height"), "высота")
        depth = _positive(row.get("depth"), "глубина")
        doors = _int(row.get("doors", 0), "двери")
        drawers = _int(row.get("drawers", 0), "ящики")
        open_sections = _int(row.get("open_sections", 0), "открытые секции")
        raw_shelves = row.get("shelves")
        shelves = (
            _int(raw_shelves, "полки") if raw_shelves is not None else None
        )
        opening = str(row.get("opening") or "hinged")
        if opening not in {"hinged", "gola", "push", "lift"}:
            raise ValueError(f"неизвестный способ открывания: {opening}")
        module_id = str(row.get("id") or f"M{index + 1}")
        raw_fronts = row.get("fronts")
        explicit_fronts = isinstance(raw_fronts, list) and bool(raw_fronts)
        fronts: list[dict[str, Any]] = []
        if open_sections:
            raise ValueError(
                f"{module_id}: открытые секции задавайте отдельным модулем "
                "«Открытый модуль», а не числом полок"
            )
        if explicit_fronts:
            # Готовый список фасадов из распознавания: сохраняем типы,
            # размеры, стекло, ниши, технику и неизвестный способ открывания.
            fronts = _explicit_fronts(raw_fronts, module_id, opening)
            doors = sum(
                1 for front in fronts
                if front.get("kind") in {"hinged", "lift"}
            )
            drawers = sum(
                1 for front in fronts if front.get("kind") == "drawer"
            )
            if kind == "open" and (
                doors or drawers
                or any(front.get("kind") != "open" for front in fronts)
            ):
                raise ValueError(
                    f"{module_id}: открытый модуль без дверей и ящиков"
                )
        else:
            # Ручной ввод по агрегированным «дверям/ящикам».
            effective_height = height
            drawer_height = effective_height
            door_height_available = effective_height
            if drawers and doors:
                # Высоту блока ящиков нельзя угадывать: 180 мм — только
                # явно подтверждённое значение, иначе ошибка.
                drawer_height = _positive(
                    row.get("drawer_stack_height"),
                    f"{module_id}: высота блока ящиков",
                )
                door_height_available = effective_height - drawer_height - 3
                if door_height_available <= 6:
                    raise ValueError(
                        f"{module_id}: ящики не оставляют места дверям"
                    )
            if kind == "open" and (doors or drawers):
                raise ValueError(
                    f"{module_id}: открытый модуль без дверей и ящиков"
                )
            if drawers and (drawer_height <= 3 * (drawers + 1) or width <= 6):
                raise ValueError(
                    f"{module_id}: недостаточно места для фасадов ящиков"
                )
            if doors and (width <= 3 * (doors + 1) or door_height_available <= 6):
                raise ValueError(f"{module_id}: недостаточно места для дверей")
            if drawers:
                gap = 3.0
                part_height = (drawer_height - gap * (drawers + 1)) / drawers
                for number in range(drawers):
                    fronts.append({
                        "id": f"{module_id}_r{number + 1}", "kind": "drawer",
                        "width_mm": round(width - 6, 1),
                        "height_mm": round(part_height, 1),
                        "storage_class": "shallow" if number == 0 else "deep",
                    })
            if doors:
                gap = 3.0
                door_width = (width - gap * (doors + 1)) / doors
                door_height = door_height_available - gap * 2
                front_kind = "lift" if opening == "lift" else "hinged"
                for number in range(doors):
                    front = {
                        "id": f"{module_id}_d{number + 1}",
                        "kind": front_kind,
                        "width_mm": round(door_width, 1),
                        "height_mm": round(door_height, 1),
                    }
                    if kind == "upper_glass":
                        front["material"] = "glass"
                    fronts.append(front)
        module = {
            "id": module_id, "kind": kind,
            "width_mm": width, "height_mm": height, "depth_mm": depth,
            "zone": "sink" if kind == "lower_sink" else (
                "cooking" if kind == "lower_oven" else "prep"
            ),
            "fronts": fronts,
        }
        if shelves is not None:
            module["shelves"] = shelves
        if kind == "upper_glass":
            module["shelf_kind"] = "glass"
        door_system = str(row.get("door_system") or "").strip()
        if door_system in {"hinged", "sliding"}:
            module["door_system"] = door_system
        elif room_type == "wardrobe":
            module["door_system"] = "hinged"
        if opening in {"gola", "push"}:
            module["handle_mode"] = opening
        if row.get("metal_frame"):
            module["metal_frame"] = True
        if row.get("internal_drawers") is not None:
            module["internal_drawers"] = _int(
                row.get("internal_drawers"), "внутренние ящики"
            )
        if row.get("niches") is not None:
            module["niches"] = _int(row.get("niches"), "ниши")
        if row.get("appliances") is not None:
            module["appliances"] = _int(row.get("appliances"), "техника")
        modules.append(module)
    return modules, room_type, warnings

def _selection(material_key: str, tier: str) -> tuple[dict, dict, dict, dict]:
    if material_key not in MATERIALS:
        raise ValueError("неизвестный материал")
    choice = MATERIALS[material_key]
    rows = _price_rows()
    fallback_materials, fallback_hardware, price_book = default_sales_selection()
    materials: dict[str, Any] = {}
    for role in ("ldsp", "facades", "edge"):
        spec = choice.get(role)
        item = None
        if spec:
            item = _find_price_item(spec[0], spec[1], rows=rows)
        if item is None:
            item = deepcopy(fallback_materials.get(role))
        item = _with_material_formats(role, item)
        if item:
            materials[role] = item

    hardware = dict(fallback_hardware)
    spec = TIERS[tier]
    hinges = _hardware_item(spec["hinges"], rows, hardware.get("hinges"))
    if hinges:
        hardware["hinges"] = hinges
    lift = _hardware_item(spec["lift"], rows, hardware.get("lift"))
    if lift:
        hardware["lift"] = lift
    glass = _find_price_item(
        ("Петли",), ("алюм", "Рамки", "доводчик"), rows=rows
    )
    if glass:
        hardware["glass_hinges"] = glass
    handles = _find_price_item(("Ручки",), ("Ручка",), rows=rows)
    if handles:
        hardware["handles"] = handles
    options = {"edge_round_m": True, "led_round_coil": True}
    return materials, hardware, price_book, options


def parse_order_text(text: str) -> dict[str, Any]:
    """Превратить заказ, написанный естественным языком, в параметры формы.

    Поддерживаются русские фразы вида: «кухня 3000×2550, глубина 560;
    5 нижних по 600 с 2 дверями; 5 верхних по 600; 2 пенала по 600;
    материал LAMARTY; пожелание: без ручек». Неизвестные фрагменты не
    выбрасываются: они сохраняются в `special_wishes` для менеджера.
    """
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("введите текст заказа")
    low = raw.casefold()
    if any(token in low for token in ("гардероб", "шкаф для одежды")):
        room_type = "wardrobe"
    elif any(token in low for token in ("ванная", "санузел", "с/у")):
        room_type = "bathroom"
    elif any(token in low for token in ("шкаф", "кабинет", "хранени", "стеллаж")):
        room_type = "storage"
    else:
        room_type = "kitchen"
    if "томлесдрев" in low:
        material = "tomlesdrev_evogloss"
    elif "акрил" in low:
        material = "lamarty_acrylic"
    else:
        material = "lamarty_evogloss"

    overall: dict[str, Any] = {}
    match = re.search(
        r"(\d{3,4})\s*(?:x|х|×|\*|\bна\b)\s*(\d{3,4})"
        r"(?:\s*(?:x|х|×|\*|\bна\b)\s*(\d{3,4}))?",
        raw,
        re.IGNORECASE,
    )
    if match:
        overall["width"] = int(match.group(1))
        overall["height"] = int(match.group(2))
        if match.group(3):
            overall["depth"] = int(match.group(3))

    def labeled(label_pattern: str, key: str) -> None:
        found = re.search(
            label_pattern + r"\s*[:=]?\s*(\d{3,4})", raw, re.IGNORECASE
        )
        if found:
            overall[key] = int(found.group(1))

    labeled(r"(?:ширин[а-я]*|шириной|\bш\b)", "width")
    labeled(r"(?:высот[а-я]*|высотой|\bв\b)", "height")
    labeled(r"(?:глубин[а-я]*|глубиной|\bг\b)", "depth")
    if (
        match
        and match.group(3) is None
        and "глубин" not in low
        and "высот" in low
    ):
        # «гардеробная 3000×600, высота 2550»: вторая размерность — глубина.
        overall.setdefault("depth", int(match.group(2)))

    group_patterns = {
        "lower": r"нижн|тумб|баз[аы]\s+под\s+мойк|мойк",
        "upper": r"верхн|навесн|антресол",
        "penal": r"пенал|высок[а-я]*\s+шкаф|шкаф|секци|секцию",
        "open": r"стеллаж|открыт[а-я]*\s+(?:модул|секц|полк)",
    }
    key_by_group = {
        "lower": {
            "count": "lower_count", "width": "lower_width",
            "height": "lower_height", "depth": "lower_depth",
            "doors": "doors_lower", "drawers": "drawers_lower",
            "shelves": "shelves_lower", "opening": "opening_lower",
        },
        "upper": {
            "count": "upper_count", "width": "upper_width",
            "height": "upper_height", "depth": "upper_depth",
            "doors": "doors_upper", "drawers": "drawers_upper",
            "shelves": "shelves_upper", "opening": "opening_upper",
        },
        "penal": {
            "count": "penal_count", "width": "penal_width",
            "height": "penal_height", "depth": "penal_depth",
            "doors": "doors_penal", "drawers": "drawers_penal",
            "shelves": "shelves_penal", "opening": "opening_penal",
        },
        "open": {
            "count": "open_count", "width": "open_width",
            "height": "open_height", "depth": "open_depth",
            "doors": "doors_open", "drawers": "drawers_open",
            "shelves": "shelves_open", "opening": "opening_open",
        },
    }
    clauses = [part.strip() for part in re.split(r"[;\n]+", raw) if part.strip()]
    for clause in clauses:
        clause_low = clause.casefold()
        for group, pattern in group_patterns.items():
            if not re.search(pattern, clause_low):
                continue
            keys = key_by_group[group]
            # «5 нижних по 600», «1 пенал по 2000», «3 верхних шкафа по 800»
            pair = re.search(
                r"(\d+)\s+[^;]*?\bпо\s*(\d{3,4})", clause, re.IGNORECASE
            )
            if pair:
                overall[keys["count"]] = int(pair.group(1))
                overall[keys["width"]] = int(pair.group(2))
            else:
                count_only = re.search(
                    r"(\d+)\s*(?:шт\.?\s*)?(?:"
                    + pattern + r")", clause, re.IGNORECASE
                )
                if count_only:
                    overall[keys["count"]] = int(count_only.group(1))
                width_only = re.search(
                    r"(?:по|ширин[а-я]*|шириной)\s*(\d{3,4})",
                    clause, re.IGNORECASE,
                )
                if width_only:
                    overall[keys["width"]] = int(width_only.group(1))
            for field, field_pattern in (
                ("doors", r"(\d+)\s*(?:двер|створ)"),
                ("drawers", r"(\d+)\s*ящик"),
                ("shelves", r"(\d+)\s*полк"),
                ("height", r"(?:высот[а-я]*|высотой)\s*(\d{3,4})"),
                ("depth", r"(?:глубин[а-я]*|глубиной)\s*(\d{3,4})"),
            ):
                found = re.search(field_pattern, clause, re.IGNORECASE)
                if found:
                    overall[keys[field]] = int(found.group(1))
            if "gola" in clause_low or "гола" in clause_low:
                overall[keys["opening"]] = "gola"
            elif "push" in clause_low or "пуш" in clause_low or "нажатие" in clause_low:
                overall[keys["opening"]] = "push"
            elif "подъем" in clause_low or "подъём" in clause_low or "лифт" in clause_low:
                overall[keys["opening"]] = "lift"
            break
    for group, pattern in group_patterns.items():
        keys = key_by_group[group]
        if any(re.search(pattern, clause.casefold()) for clause in clauses):
            overall.setdefault(keys["count"], 1)
    if overall.get("open_count"):
        if overall.get("height") and "open_height" not in overall:
            overall["open_height"] = overall["height"]
        shelves_match = re.search(r"(\d+)\s*полк", low)
        if shelves_match:
            overall.setdefault("shelves_open", int(shelves_match.group(1)))

    wishes_match = re.search(
        r"(?:пожелани[ея]|особые(?:\s+пожелания)?|примечани[ея])\s*[:\-]\s*(.+)$",
        raw,
        re.IGNORECASE | re.DOTALL,
    )
    special_wishes = wishes_match.group(1).strip() if wishes_match else ""
    parsed: dict[str, Any] = {
        "room_type": room_type,
        "material": material,
        "overall": overall,
        "special_wishes": special_wishes,
        "source_text": raw,
    }
    if "раздвиж" in low or "купе" in low:
        parsed["door_system"] = "sliding"
    rows, warnings = generate_module_rows(parsed)
    parsed["modules"] = rows
    parsed["layout_warnings"] = warnings
    return parsed


def _merge_text_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("modules"):
        return payload
    text = str(payload.get("text") or "").strip()
    if not text:
        return payload
    parsed = parse_order_text(text)
    for key in ("room_type", "material", "special_wishes"):
        if payload.get(key):
            parsed[key] = payload[key]
    return parsed


def _manual_options(payload: dict[str, Any]) -> dict[str, Any]:
    """Явные опции из API/текста заказа — без включения всего автокомплекта."""
    options = dict(payload.get("options") or {})
    wishes = str(payload.get("special_wishes") or "").casefold()
    if "подсвет" in wishes or "led" in wishes:
        options.setdefault("led", True)
    if "сушк" in wishes:
        options.setdefault("drying_rack", True)
    if "лоток" in wishes or "столовых прибор" in wishes:
        options.setdefault("cutlery_tray", True)
    if "гигиен" in wishes:
        options.setdefault("hygienic_mat", True)
    return options


def estimate_manual_order(payload: dict[str, Any]) -> dict[str, Any]:
    payload = _merge_text_payload(payload)
    modules, room_type, layout_warnings = _build_modules_with_meta(payload)
    material_key = str(payload.get("material") or "lamarty_evogloss")
    zone_type = ZONE_BY_ROOM[room_type]
    hardware_catalog = _current_hardware_catalog()
    manual_options = _manual_options(payload)
    variants = {}
    for tier in ("standard", "premium", "vip"):
        filling = propose_kitchen_filling(deepcopy(modules), room_type=room_type)
        selections = select_drawer_systems(
            filling["modules"], tier=tier, catalog=hardware_catalog
        )
        apply_drawer_selections(filling["modules"], selections)
        selected_front_ids = {
            str(front_id)
            for front_id, selection in selections.items()
            if isinstance(selection, dict)
            and selection.get("status") == "selected"
        }
        if selected_front_ids:
            # После успешного подбора системы требование «выберите
            # hardware_selection» больше не unresolved; иначе менеджер видел
            # ложную ошибку при уже выбранной и посчитанной системе ящика.
            filling["unresolved"] = [
                item for item in (filling.get("unresolved") or [])
                if not (
                    isinstance(item, dict)
                    and item.get("field") == "hardware_selection"
                    and str(item.get("front") or "") in selected_front_ids
                )
            ]
        materials, hardware, price_book, options = _selection(material_key, tier)
        options = {**options, **manual_options}
        result = estimate_sales_kitchen(
            modules, selected_materials=materials,
            selected_hardware=hardware, price_book=price_book,
            zone_type=zone_type, filling=filling, options=options,
        )
        lines = [{
            "kind": line.kind, "name": line.name,
            "quantity": line.quantity, "unit": line.unit,
            "unit_price": line.unit_price, "amount": line.amount,
            "sku": line.sku, "price_source": line.price_source,
            "reason": line.reason,
        } for line in result.lines]
        unresolved_items = list(filling.get("unresolved") or [])
        for missing in result.missing_prices:
            entry = {"field": "price", "item": str(missing)}
            if entry not in unresolved_items:
                unresolved_items.append(entry)
        variants[tier] = {
            "label": TIERS[tier]["label"],
            "cost_price": round(float(result.cost_breakdown.cost_price), 2),
            "final_cash": round(float(result.cost_breakdown.final_cash), 2),
            "final_noncash": round(float(result.cost_breakdown.final_noncash), 2),
            "can_issue_kp": bool(result.can_issue_kp),
            "missing_prices": list(result.missing_prices),
            "blocking_reasons": list(result.blocking_reasons),
            "unresolved": unresolved_items,
            "purpose_counts": filling.get("purpose_counts"),
            "purposes": {
                module["id"]: (
                    module.get("filling_proposal") or {}
                ).get("purpose")
                for module in filling["modules"]
            },
            "drawer_selections": selections,
            # Явные фасады и результаты предложения наполнения сохраняются
            # в ответе: типы, размеры, стекло, ниши, техника, открывание.
            "modules": filling["modules"],
            "shelves_unknown": [
                module["id"] for module in filling["modules"]
                if (module.get("filling_proposal") or {}).get("shelves") is None
            ],
            "materials_used": {
                role: {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "price": item.get("price"),
                    "unit": item.get("price_unit"),
                    "sku": item.get("sku"),
                }
                for role, item in materials.items()
            },
            "hardware_used": {
                role: {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "price": item.get("price"),
                    "sku": item.get("sku"),
                }
                for role, item in hardware.items()
                if isinstance(item, dict)
            },
            "lines": lines,
            "line_total": round(sum(line["amount"] for line in lines), 2),
            "lines_match": abs(
                sum(line["amount"] for line in lines)
                - float(result.cost_breakdown.cost_price)
            ) <= 0.02,
            # Внутренняя смета: эти поля не выводятся в клиентском КП.
            "internal": {
                "manufacturing": round(float(result.cost_breakdown.manufacturing), 2),
                "installation": round(float(result.cost_breakdown.installation), 2),
                "measurement": round(float(result.cost_breakdown.measurement), 2),
                "delivery_client": round(float(result.cost_breakdown.delivery_client), 2),
                "design": round(float(result.cost_breakdown.design), 2),
                "overhead": round(float(result.cost_breakdown.overhead), 2),
                "risk_reserve": round(float(result.cost_breakdown.risk_reserve), 2),
                "subtotal": round(float(result.cost_breakdown.subtotal), 2),
                "profit": round(float(result.cost_breakdown.profit), 2),
                "tech_director": round(float(result.cost_breakdown.tech_director), 2),
                "tax_base": round(float(result.cost_breakdown.tax_base), 2),
                "tax_accrual": round(float(result.cost_breakdown.tax_accrual), 2),
                "net_profit": round(float(result.cost_breakdown.net_profit), 2),
                "below_cost": bool(result.cost_breakdown.below_cost),
            },
        }
    return {
        "room_type": room_type,
        "material": MATERIALS[material_key]["label"],
        "material_key": material_key,
        "overall": (
            payload.get("overall")
            if isinstance(payload.get("overall"), dict)
            else {}
        ),
        "special_wishes": str(payload.get("special_wishes") or ""),
        "layout_warnings": layout_warnings,
        "price_source": "current_price_list",
        "modules": modules,
        "variants": variants,
    }


def _kp_money(value: Any) -> str:
    return f"{float(value or 0):,.0f}".replace(",", " ") + " ₽"


def _client_material_text(variant: dict[str, Any]) -> str:
    """Только названия материалов/фурнитуры, без закупочных цен и артикулов."""
    materials = variant.get("materials_used") or {}
    return "; ".join(
        f"{MATERIAL_ROLE_TITLES.get(role, role)}: "
        f"{item.get('name') or role}"
        for role, item in materials.items()
        if isinstance(item, dict)
    )


def _client_hardware_text(variant: dict[str, Any]) -> str:
    """Фурнитура, реально попавшая в расчёт (а не весь каталог выбора)."""
    names = [
        str(line.get("name"))
        for line in variant.get("lines") or []
        if line.get("kind") in {"hinge", "drawer", "lift", "handle"}
        and line.get("name")
    ]
    return "; ".join(dict.fromkeys(names))


def _client_module_rows(variant: dict[str, Any]) -> str:
    from html import escape

    rows = []
    for index, module in enumerate(variant.get("modules") or [], start=1):
        fronts = module.get("fronts") or []
        doors = sum(1 for f in fronts if f.get("kind") in {"hinged", "lift"})
        drawers = sum(1 for f in fronts if f.get("kind") == "drawer")
        proposal = module.get("filling_proposal") or {}
        purpose = proposal.get("purpose")
        purpose_text = PURPOSE_TITLES.get(str(purpose), str(purpose or "—"))
        rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{escape(str(MODULE_TYPE_TITLES.get(str(module.get('kind')), module.get('kind') or '')))}</td>"
            f"<td>{escape(str(module.get('width_mm') or ''))}×"
            f"{escape(str(module.get('height_mm') or ''))}×"
            f"{escape(str(module.get('depth_mm') or ''))}</td>"
            f"<td>{doors}</td>"
            f"<td>{drawers}</td>"
            f"<td>{escape(purpose_text)}</td>"
            f"<td>{escape(str(proposal.get('shelves') if proposal.get('shelves') is not None else '—'))}</td>"
            "</tr>"
        )
    return "".join(rows)


def render_client_kp(
    result: dict[str, Any], payload: dict[str, Any] | None = None,
) -> str:
    """Клиентское КП: состав, материалы, преимущества и итоговые цены.

    В документ намеренно не попадают себестоимость, закупочные цены,
    артикулы, спецификация и прибыль. Это не утверждённое КП: движок
    продажного контура оставляет ``can_issue_kp=false`` до подтверждения
    менеджера/технолога.
    """
    from datetime import date, timedelta
    from html import escape

    title = "Предварительное коммерческое предложение"
    valid_until = (date.today() + timedelta(days=14)).isoformat()
    variants = result.get("variants") or {}
    cards = []
    for tier in ("standard", "premium", "vip"):
        variant = variants.get(tier) or {}
        label = str(variant.get("label") or tier)
        description = TIERS.get(tier, {}).get("description", "")
        material_text = _client_material_text(variant)
        hardware_text = _client_hardware_text(variant)
        module_rows = _client_module_rows(variant)
        status = (
            "Предварительный расчёт; состав и итог подлежат подтверждению."
            if not variant.get("can_issue_kp")
            else "Расчёт готов к согласованию."
        )
        cards.append(
            f"<section class=\"variant\"><h2>{escape(label)}</h2>"
            f"<p class=\"muted\">{escape(status)}</p>"
            f"<p class=\"advantage\"><b>Преимущества комплектации:</b> {escape(description)}"
            f"{(' Фурнитура: ' + escape(hardware_text) + '.') if hardware_text else ''}</p>"
            f"<p><b>Материалы:</b> {escape(material_text or 'по согласованию')}</p>"
            "<h3>Состав мебели</h3><table><tr><th>№</th><th>Изделие / модуль</th>"
            "<th>Ш×В×Г, мм</th><th>Дверей</th><th>Ящиков</th>"
            "<th>Назначение</th><th>Полок</th></tr>"
            f"{module_rows}</table>"
            "<table class=\"summary\">"
            f"<tr><th>Наличная оплата</th><td><b>{_kp_money(variant.get('final_cash'))}</b></td></tr>"
            f"<tr><th>Безналичная оплата</th><td><b>{_kp_money(variant.get('final_noncash'))}</b></td></tr>"
            "</table></section>"
        )
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>{escape(title)}</title>
<style>
body{{font-family:Arial,sans-serif;margin:24px;color:#1f2937}}
h1{{font-size:22px}} .variant{{border-top:3px solid #2f6fed;margin-top:22px;padding-top:8px}}
table{{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:12px}}
td,th{{border:1px solid #d8dee9;padding:5px;text-align:left;vertical-align:top}}
th{{background:#f2f5fa}}.muted{{color:#6b7280;font-size:12px}}
.advantage{{background:#f7faff;border-left:3px solid #2f6fed;padding:6px 8px}}
.notice{{border:1px solid #f0b429;background:#fffbea;padding:10px;margin:12px 0}}
</style></head><body>
<h1>{escape(title)}</h1>
<p class="muted">Действует до {valid_until}. Заказ: {escape(str((payload or {}).get('special_wishes') or 'по параметрам'))}.</p>
<div class="notice">Предварительный документ. Не является офертой; цены и состав
подлежат подтверждению менеджером и технологом.</div>
<p>Условия: предоплата 50 %, срок изготовления 30 рабочих дней, гарантия
24 месяца. Замер, доставка и монтаж согласуются отдельно; доставка включена
в итоговую стоимость по согласованному адресу.</p>
{''.join(cards)}
</body></html>"""


def render_internal_estimate(
    result: dict[str, Any], payload: dict[str, Any] | None = None,
) -> str:
    """Внутренняя смета: себестоимость, прибыль, закупка и артикулы.

    Документ предназначен только менеджеру/технологу и не передаётся клиенту.
    """
    from html import escape

    title = "Внутренняя смета — служебный документ"
    variants = result.get("variants") or {}
    cards = []
    for tier in ("standard", "premium", "vip"):
        variant = variants.get(tier) or {}
        internal = variant.get("internal") or {}
        modules = variant.get("modules") or []
        module_rows = "".join(
            "<tr>"
            f"<td>{escape(str(m.get('id') or ''))}</td>"
            f"<td>{escape(str(m.get('kind') or ''))}</td>"
            f"<td>{escape(str(m.get('width_mm') or ''))}×"
            f"{escape(str(m.get('height_mm') or ''))}×"
            f"{escape(str(m.get('depth_mm') or ''))}</td>"
            f"<td>{len(m.get('fronts') or [])}</td>"
            f"<td>{escape(str((m.get('filling_proposal') or {}).get('purpose') or '—'))}</td>"
            f"<td>{escape(str((m.get('filling_proposal') or {}).get('shelves') if (m.get('filling_proposal') or {}).get('shelves') is not None else '—'))}</td>"
            "</tr>"
            for m in modules
        )
        lines = variant.get("lines") or []
        purchase_rows = "".join(
            "<tr>"
            f"<td>{escape(str(line.get('name') or ''))}</td>"
            f"<td style=\"text-align:right\">{escape(str(line.get('quantity') or ''))} "
            f"{escape(str(line.get('unit') or ''))}</td>"
            f"<td style=\"text-align:right\">{_kp_money(line.get('unit_price'))}</td>"
            f"<td style=\"text-align:right\">{_kp_money(line.get('amount'))}</td>"
            f"<td>{escape(str(line.get('sku') or line.get('price_source') or ''))}</td>"
            "</tr>"
            for line in lines
        )
        missing = variant.get("missing_prices") or []
        cards.append(
            f"<section class=\"variant\"><h2>{escape(str(variant.get('label') or tier))}</h2>"
            "<table class=\"summary\">"
            f"<tr><th>Себестоимость</th><td><b>{_kp_money(variant.get('cost_price'))}</b></td></tr>"
            f"<tr><th>Изготовление</th><td>{_kp_money(internal.get('manufacturing'))}</td></tr>"
            f"<tr><th>Монтаж</th><td>{_kp_money(internal.get('installation'))}</td></tr>"
            f"<tr><th>Замер</th><td>{_kp_money(internal.get('measurement'))}</td></tr>"
            f"<tr><th>Проектирование</th><td>{_kp_money(internal.get('design'))}</td></tr>"
            f"<tr><th>Прочие расходы</th><td>{_kp_money(internal.get('overhead'))}</td></tr>"
            f"<tr><th>Прибыль</th><td>{_kp_money(internal.get('profit'))}</td></tr>"
            f"<tr><th>Технический директор</th><td>{_kp_money(internal.get('tech_director'))}</td></tr>"
            f"<tr><th>Доставка клиенту</th><td>{_kp_money(internal.get('delivery_client'))}</td></tr>"
            f"<tr><th>Наличные</th><td><b>{_kp_money(variant.get('final_cash'))}</b></td></tr>"
            f"<tr><th>Безнал</th><td><b>{_kp_money(variant.get('final_noncash'))}</b></td></tr>"
            f"<tr><th>УСН (управленческий результат)</th><td>{_kp_money(internal.get('tax_accrual'))}</td></tr>"
            f"<tr><th>Чистая прибыль</th><td>{_kp_money(internal.get('net_profit'))}</td></tr>"
            f"<tr><th>Строк закупки / missing</th><td>{len(lines)} / {len(missing)}</td></tr>"
            "</table>"
            "<h3>Состав модулей</h3><table><tr><th>ID</th><th>Тип</th>"
            "<th>Ш×В×Г, мм</th><th>Фасадов</th><th>Назначение</th><th>Полок</th></tr>"
            f"{module_rows}</table>"
            "<h3>Закупочная спецификация (служебная)</h3>"
            "<table><tr><th>Позиция</th><th>Кол-во</th><th>Цена закупки</th>"
            f"<th>Сумма</th><th>Артикул / источник</th></tr>{purchase_rows}</table></section>"
        )
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>{escape(title)}</title>
<style>
body{{font-family:Arial,sans-serif;margin:24px;color:#1f2937}}
h1{{font-size:22px}} .variant{{border-top:3px solid #8b5cf6;margin-top:22px;padding-top:8px}}
table{{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:12px}}
td,th{{border:1px solid #d8dee9;padding:5px;text-align:left;vertical-align:top}}
th{{background:#f5f3ff}}
.notice{{border:1px solid #b91c1c;background:#fef2f2;padding:10px;margin:12px 0}}
</style></head><body>
<h1>{escape(title)}</h1>
<div class="notice">Служебный документ. Содержит себестоимость, закупочные цены,
прибыль и артикулы. Не передавать клиенту.</div>
<p>Заказ: {escape(str((payload or {}).get('special_wishes') or 'по параметрам'))}.</p>
{''.join(cards)}
</body></html>"""


def render_preliminary_kp(
    result: dict[str, Any], payload: dict[str, Any] | None = None,
) -> str:
    """Совместимый алиас клиентского КП.

    Старое имя осталось для вызовов этапа 10, но документ теперь всегда
    клиентский и не содержит внутренних данных.
    """
    return render_client_kp(result, payload)


SALES_MANUAL_HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Ручной ввод — SALES MVP</title>
<style>
:root {
  color-scheme:light;
  --bg:#f7f3ec; --surface:rgba(255,253,249,.86); --surface-2:rgba(255,255,255,.62);
  --line:rgba(126,97,55,.18); --gold:#b28545; --gold-2:#8a632c;
  --ink:#211b14; --muted:#776e62; --danger:#b3261e;
  --shadow:0 24px 64px rgba(91,68,35,.12);
}
*{box-sizing:border-box}
body{
  margin:0;font-family:"Segoe UI",system-ui,Arial,sans-serif;color:var(--ink);min-height:100vh;
  background:
    radial-gradient(1100px 600px at 78% -10%,rgba(216,181,115,.34),transparent 62%),
    radial-gradient(900px 520px at 0% 100%,rgba(196,146,120,.18),transparent 58%),
    linear-gradient(135deg,#fbf8f2,#f2ebe0 55%,#faf5ec);
  background-size:180% 180%;animation:bgDrift 24s ease-in-out infinite;
}
a{color:var(--gold-2)}
.topbar{
  position:sticky;top:0;z-index:50;display:flex;flex-wrap:wrap;gap:16px;
  align-items:center;justify-content:space-between;padding:16px 30px;
  background:rgba(255,252,246,.82);backdrop-filter:blur(18px);
  border-bottom:1px solid var(--line);
}
.brand{display:flex;align-items:center;gap:13px;text-decoration:none;color:var(--ink)}
.brand-mark{
  width:42px;height:42px;display:grid;place-items:center;border-radius:12px;
  background:linear-gradient(135deg,#e9cc98,#b28545);color:#2a1c0b;
  font-family:Georgia,"Times New Roman",serif;font-weight:700;
}
.brand-name{display:block;font-family:Georgia,"Times New Roman",serif;font-size:19px;letter-spacing:.18em;line-height:1.1}
.brand-sub{display:block;margin-top:4px;color:var(--muted);font-size:10px;letter-spacing:.18em;text-transform:uppercase}
nav{display:flex;flex-wrap:wrap;gap:7px}
nav a{color:var(--muted);text-decoration:none;font-size:13px;padding:9px 14px;border-radius:999px;border:1px solid transparent;transition:transform .2s ease,background .2s ease,color .2s ease}
nav a:hover{color:var(--gold-2);background:rgba(178,133,69,.10);transform:translateY(-1px)}
nav a.active{color:#fdf6e8;font-weight:600;background:linear-gradient(135deg,#2f2418,#4a3823);border-color:rgba(255,255,255,.25)}
.shell{max-width:1180px;margin:0 auto;padding:34px 22px 80px}
.page-head{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:20px}
.back-link{display:inline-flex;align-items:center;gap:7px;color:var(--gold-2);text-decoration:none;font-size:13px;margin-bottom:10px}
.back-link{transition:transform .2s ease}
.back-link:hover{color:var(--gold);transform:translateX(-4px)}
h1{font-family:Georgia,"Times New Roman",serif;font-weight:500;font-size:clamp(30px,4vw,46px);margin:0 0 8px;line-height:1.05}
.lead{color:var(--muted);font-size:14px;line-height:1.65;margin:0;max-width:760px}
.panel{
  background:var(--surface);border:1px solid var(--line);border-radius:18px;
  padding:20px;margin-bottom:16px;box-shadow:var(--shadow);backdrop-filter:blur(12px);
  overflow-x:auto;animation:riseIn .55s cubic-bezier(.2,.8,.2,1) both;
}
.panel:nth-of-type(2){animation-delay:.07s}
.panel:nth-of-type(3){animation-delay:.12s}
.panel h2{font-family:Georgia,"Times New Roman",serif;font-weight:500;color:var(--gold-2)}
table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid rgba(126,97,55,.12);padding:7px 6px;text-align:left;font-size:13px}
th{color:var(--gold);font-size:11px;text-transform:uppercase;letter-spacing:.1em}
input,select,textarea{
  background:rgba(255,255,255,.90) !important;color:var(--ink) !important;
  border:1px solid rgba(126,97,55,.26) !important;border-radius:8px;padding:6px 8px;font:inherit;
}
input:focus,select:focus,textarea:focus{
  outline:none;border-color:var(--gold) !important;box-shadow:0 0 0 3px rgba(178,133,69,.16);
}
select option{background:#fffdf9;color:var(--ink)}
input[type=number]{width:76px}
input[type=checkbox]{width:auto !important;accent-color:var(--gold)}
textarea{width:100%;min-height:82px;padding:10px 12px;font-size:13px;box-sizing:border-box}
button{
  padding:8px 14px;border:1px solid var(--line);border-radius:999px;
  background:rgba(255,255,255,.72);color:var(--ink);cursor:pointer;font:inherit;
  transition:transform .2s ease,border-color .2s ease,box-shadow .2s ease;
}
button:hover{border-color:var(--gold);transform:translateY(-2px);box-shadow:0 10px 22px rgba(91,68,35,.10)}
button:active{transform:translateY(0) scale(.98)}
button:disabled{opacity:.55;cursor:wait}
button.primary{
  background:linear-gradient(135deg,#e9cc98,#b28545);border-color:transparent;
  color:#24170a;font-weight:600;box-shadow:0 10px 24px rgba(150,108,52,.18);
}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.card{
  background:var(--surface);border:1px solid var(--line);border-radius:16px;
  padding:16px;box-shadow:var(--shadow);
  animation:riseIn .55s cubic-bezier(.2,.8,.2,1) both;
}
.card h3{font-family:Georgia,"Times New Roman",serif;font-weight:500;color:var(--gold-2)}
.muted{color:var(--muted);font-size:12px}.err{color:var(--danger);white-space:pre-wrap}
details{margin:8px 0}summary{cursor:pointer;color:var(--gold-2)}
@keyframes bgDrift{0%,100%{background-position:0% 50%}50%{background-position:100% 50%}}
@keyframes riseIn{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:translateY(0)}}
@media (max-width:900px){
  .topbar{padding:14px 16px}.brand-sub{display:none}
  .shell{padding:24px 14px 60px}
  .grid{grid-template-columns:1fr !important}
}
@media (prefers-reduced-motion:reduce){*{transition:none !important;animation:none !important}}
</style>
</head>
<body>
<header class="topbar">
  <a class="brand" href="/">
    <span class="brand-mark">ПМ</span>
    <span><span class="brand-name">ПРО МЕБЕЛЬ</span><span class="brand-sub">корпусная мебель · расчёт и КП</span></span>
  </a>
  <nav>
    <a href="/">Главная</a>
    <a class="active" href="/sales">Ручной калькулятор</a>
    <a href="/recognition-workbench">Распознавание корпусов</a>
    <a href="/recognition-diagnostics">Диагностика распознавания</a>
  </nav>
</header>
<main class="shell">
<div class="page-head">
  <div>
    <a class="back-link" href="/">← На главную</a>
    <h1>Ручной калькулятор</h1>
    <p class="lead">Опишите заказ текстом или голосом, либо задайте габариты и модули вручную. Калькулятор соберёт состав, рассчитает три варианта, внутреннюю смету и клиентское КП.</p>
  </div>
</div>
<div class="panel">
  <h2 style="font-size:17px;margin-top:0">Заказ текстом или голосом</h2>
  <p class="muted">Например: «кухня 3000×2550, глубина 560; 5 нижних по 600 с 2 дверями; 5 верхних по 600; 2 пенала по 600 с 2 дверями; материал LAMARTY; пожелание: без ручек».</p>
  <textarea id="order_text" placeholder="Опишите заказ обычными словами…"></textarea>
  <p>
    <button type="button" onclick="parseText()">Разобрать текст</button>
    <button type="button" onclick="startVoiceInput()" id="voiceBtn">🎙 Голос</button>
    <span class="muted" id="voiceHint">Голосовой ввод подключается через браузер; текст можно исправить перед расчётом.</span>
  </p>
</div>
<div class="panel">
  <label>Тип помещения:
    <select id="room_type">
      <option value="kitchen">Кухня</option>
      <option value="wardrobe">Гардеробная</option>
      <option value="bathroom">Ванная</option>
      <option value="storage">Шкаф / хранение</option>
    </select>
  </label>
  &nbsp; <label>Материалы:
    <select id="material">
      <option value="lamarty_evogloss">LAMARTY однотон + EVOGLOSS 18 мм</option>
      <option value="tomlesdrev_evogloss">ТОМЛЕСДРЕВ + EVOGLOSS 18 мм</option>
      <option value="lamarty_acrylic">LAMARTY + акриловые фасады</option>
      <option value="tomlesdrev_ldsp">ТОМЛЕСДРЕВ: корпус и фасады ЛДСП 16 мм</option>
    </select>
  </label>
  &nbsp; <label>Двери:
    <select id="door_system">
      <option value="hinged">Распашные</option>
      <option value="sliding">Раздвижные</option>
    </select>
  </label>
  <h2 style="font-size:17px;margin-bottom:4px">Общие параметры и ряды</h2>
  <p class="muted">Задайте габарит и количество корпусов — система соберёт модули, а полки и назначения предложит по технологическим правилам компании. Ш, В, Г модулей — размеры корпуса без ножек и столешницы.</p>
  <div class="grid" style="display:grid;grid-template-columns:repeat(4,minmax(120px,1fr));gap:8px">
    <label>Общая ширина, мм<br><input id="o_width" type="number" value="3000"></label>
    <label>Общая высота, мм<br><input id="o_height" type="number" value="2550"></label>
    <label>Глубина корпуса, мм<br><input id="o_depth" type="number" value="560"></label>
    <label>Особые пожелания<br><input id="special_wishes" type="text" placeholder="без ручек, подсветка…" style="width:100%"></label>
    <label>Нижних баз, шт<br><input id="o_lower_count" type="number" min="0" value="5"></label>
    <label>Ширина нижней, мм<br><input id="o_lower_width" type="number" min="0" value="600"></label>
    <label>Высота нижней, мм<br><input id="o_lower_height" type="number" min="0" value="820"></label>
    <label>Глубина нижней, мм<br><input id="o_lower_depth" type="number" min="0" value="560"></label>
    <label>Верхних баз, шт<br><input id="o_upper_count" type="number" min="0" value="5"></label>
    <label>Ширина верхней, мм<br><input id="o_upper_width" type="number" min="0" value="600"></label>
    <label>Высота верхней, мм<br><input id="o_upper_height" type="number" min="0" value="720"></label>
    <label>Глубина верхней, мм<br><input id="o_upper_depth" type="number" min="0" value="350"></label>
    <label>Пеналов, шт<br><input id="o_penal_count" type="number" min="0" value="0"></label>
    <label>Ширина пенала, мм<br><input id="o_penal_width" type="number" min="0" value="600"></label>
    <label>Высота пенала, мм<br><input id="o_penal_height" type="number" min="0" value="2100"></label>
    <label>Глубина пенала, мм<br><input id="o_penal_depth" type="number" min="0" value="560"></label>
    <label>Дверей в нижней<br><input id="o_doors_lower" type="number" min="0" value="1"></label>
    <label>Дверей в верхней<br><input id="o_doors_upper" type="number" min="0" value="1"></label>
    <label>Дверей в пенале<br><input id="o_doors_penal" type="number" min="0" value="2"></label>
    <label>Ящиков в нижней<br><input id="o_drawers_lower" type="number" min="0" value="0"></label>
    <label>Ящиков в верхней<br><input id="o_drawers_upper" type="number" min="0" value="0"></label>
    <label>Высота блока ящиков<br><input id="o_drawer_stack_height" type="number" min="0" placeholder="подтвердите"></label>
  </div>
  <p>
    <label><input id="opt_led" type="checkbox"> LED-подсветка</label>
    <label><input id="opt_drying" type="checkbox"> сушка</label>
    <label><input id="opt_cutlery" type="checkbox"> лоток</label>
    <label><input id="opt_hygienic" type="checkbox"> гигиенический поддон</label>
    <label><input id="opt_gola_vertical" type="checkbox"> GOLA только вертикальный</label>
    <label><input id="opt_metal_frame" type="checkbox"> металлокаркас (1 компл.)</label>
    <label>Внутренних ящиков, шт <input id="opt_internal_drawers" type="number" min="0" value="0" style="width:60px"></label>
  </p>
  <p><button type="button" onclick="buildFromOverall()">Собрать модули по габаритам</button></p>
  <p class="muted">Ш, В, Г — размеры корпуса без ножек и столешницы. Для смешанного модуля укажите высоту блока ящиков. Открытые секции добавляйте отдельным модулем.</p>
  <p class="muted">Таймер заполнения: <b id="timer">0</b> с. Цель — до 10 минут.</p>
  <table>
    <thead><tr>
      <th>Тип модуля</th><th>Ш</th><th>В</th><th>Г</th><th>Двери</th><th>Ящики</th>
      <th>Блок ящиков, мм</th><th>Полки</th><th>Открывание</th><th></th>
    </tr></thead>
    <tbody id="rows"></tbody>
  </table>
  <p>
    <button type="button" onclick="addPreset('lower_base')">+ нижняя база</button>
    <button type="button" onclick="addPreset('upper_base')">+ верхний шкаф</button>
    <button type="button" onclick="addPreset('penal')">+ пенал</button>
    <button type="button" onclick="addPreset('open')">+ стеллаж</button>
    <button type="button" onclick="addPreset('tall_fridge')">+ пенал под холодильник</button>
    <button type="button" class="primary" onclick="submitOrder()" id="submitBtn">Рассчитать 3 варианта</button>
  </p>
  <div id="status" class="muted"></div>
  <div id="error" class="err"></div>
</div>
<div id="results" class="grid"></div>
</main>
<script>
const MODULE_TYPES = [
  ["lower_base","Нижняя база"],["drawer_base","База с ящиками"],
  ["upper_base","Верхний шкаф"],["upper_glass","Верхний стеклянный"],
  ["penal","Пенал / шкаф"],["lower_sink","Тумба под мойку"],
  ["lower_oven","Тумба под духовку"],["open","Открытый модуль"],
  ["corner","Угловой модуль"],["tall_fridge","Пенал под холодильник"]
];
const PRESETS = {
  lower_base:{type:'lower_base',width:600,height:820,depth:560,doors:1,drawers:0,opening:'hinged'},
  upper_base:{type:'upper_base',width:600,height:720,depth:300,doors:1,drawers:0,opening:'hinged'},
  penal:{type:'penal',width:600,height:2550,depth:560,doors:2,drawers:0,opening:'hinged'},
  open:{type:'open',width:1000,height:2000,depth:400,doors:0,drawers:0,shelves:5,opening:'hinged'},
  tall_fridge:{type:'tall_fridge',width:600,height:2100,depth:560,doors:0,drawers:0,opening:'hinged'}
};
function addPreset(kind){addRow(PRESETS[kind]||{})}
function addRow(v={}){
  const tr=document.createElement('tr');
  tr._rich=v.fronts?JSON.parse(JSON.stringify(v)):null;
  const types=MODULE_TYPES.map(([k,l])=>`<option value="${k}" ${v.type===k?'selected':''}>${l}</option>`).join('');
  const opening=v.opening||'hinged';
  tr.innerHTML=`<td><select class="type">${types}</select></td>
    <td><input class="width" type="number" value="${v.width||600}"></td>
    <td><input class="height" type="number" value="${v.height||820}"></td>
    <td><input class="depth" type="number" value="${v.depth||560}"></td>
    <td><input class="doors" type="number" min="0" value="${v.doors??1}"></td>
    <td><input class="drawers" type="number" min="0" value="${v.drawers??0}"></td>
    <td><input class="drawer_stack_height" type="number" min="0" placeholder="если есть двери" value="${v.drawer_stack_height??''}"></td>
    <td><input class="shelves" type="number" min="0" value="${v.shelves??''}"></td>
    <td><select class="opening">
      <option value="hinged" ${opening==='hinged'?'selected':''}>Петли / ручки</option>
      <option value="gola" ${opening==='gola'?'selected':''}>GOLA</option>
      <option value="push" ${opening==='push'?'selected':''}>Push</option>
      <option value="lift" ${opening==='lift'?'selected':''}>Подъёмник</option>
    </select></td>
    <td><button type="button" title="Копировать модуль" onclick="duplicateRow(this)">⧉</button>
        <button type="button" onclick="this.closest('tr').remove()">×</button></td>`;
  document.getElementById('rows').appendChild(tr);
}
let started=performance.now();
let timerHandle=setInterval(()=>{document.getElementById('timer').textContent=Math.round((performance.now()-started)/1000)},500);
function collectRow(tr){
    const row={
      type:tr.querySelector('.type').value,
      width:+tr.querySelector('.width').value,
      height:+tr.querySelector('.height').value,
      depth:+tr.querySelector('.depth').value,
      doors:+tr.querySelector('.doors').value,
      drawers:+tr.querySelector('.drawers').value,
      ...(tr.querySelector('.drawer_stack_height').value!==''?{drawer_stack_height:+tr.querySelector('.drawer_stack_height').value}:{}),
      ...(tr.querySelector('.shelves').value!==''?{shelves:+tr.querySelector('.shelves').value}:{}),
      opening:tr.querySelector('.opening').value
    };
    if(tr._rich){
      const rich=tr._rich;
      for(const key of ['id','niches','appliances','source_type','source_module_id','has_glass','door_system','handle_mode']){
        if(rich[key]!==undefined)row[key]=rich[key];
      }
      if(Array.isArray(rich.fronts)){
        const richDoors=rich.fronts.filter(f=>f.kind==='hinged'||f.kind==='lift').length;
        const richDrawers=rich.fronts.filter(f=>f.kind==='drawer').length;
        if(richDoors===row.doors&&richDrawers===row.drawers){
          row.fronts=rich.fronts;
        }else{
          // Пользователь изменил количество дверей/ящиков: явные
          // фасады больше не соответствуют вводу, не подменяем их молча.
          row._fronts_stale=true;
        }
      }
    }
    return row;
}
function collect(){
  return Array.from(document.querySelectorAll('#rows tr')).map(tr=>collectRow(tr));
}
function duplicateRow(button){
  const tr=button.closest('tr');
  const data=collectRow(tr);
  addRow(data);
  const target=document.getElementById('rows').lastElementChild;
  if(target && tr._rich) target._rich=JSON.parse(JSON.stringify(tr._rich));
}
function replaceRows(rows){
  const body=document.getElementById('rows');body.innerHTML='';
  for(const row of rows) addRow(row);
}
function overallPayload(){
  const num=id=>{const v=document.getElementById(id).value;return v===''?undefined:+v};
  return {
    room_type:document.getElementById('room_type').value,
    material:document.getElementById('material').value,
    door_system:document.getElementById('door_system').value,
    special_wishes:document.getElementById('special_wishes').value,
    options:{
      ...(document.getElementById('opt_led').checked?{led:true}:{}),
      ...(document.getElementById('opt_drying').checked?{drying_rack:true}:{}),
      ...(document.getElementById('opt_cutlery').checked?{cutlery_tray:true}:{}),
      ...(document.getElementById('opt_hygienic').checked?{hygienic_mat:true}:{}),
      ...(document.getElementById('opt_gola_vertical').checked?{gola_vertical_only:true}:{}),
      ...(document.getElementById('opt_metal_frame').checked?{metal_frame:true}:{}),
      ...(+document.getElementById('opt_internal_drawers').value>0?{internal_drawers:+document.getElementById('opt_internal_drawers').value}:{})
    },
    overall:{
      width:num('o_width'),height:num('o_height'),depth:num('o_depth'),
      lower_count:num('o_lower_count'),lower_width:num('o_lower_width'),
      lower_height:num('o_lower_height'),lower_depth:num('o_lower_depth'),
      upper_count:num('o_upper_count'),upper_width:num('o_upper_width'),
      upper_height:num('o_upper_height'),upper_depth:num('o_upper_depth'),
      penal_count:num('o_penal_count'),penal_width:num('o_penal_width'),
      penal_height:num('o_penal_height'),penal_depth:num('o_penal_depth'),
      doors_lower:num('o_doors_lower'),doors_upper:num('o_doors_upper'),
      doors_penal:num('o_doors_penal'),drawers_lower:num('o_drawers_lower'),
      drawers_upper:num('o_drawers_upper'),
      drawer_stack_height:num('o_drawer_stack_height')
    }
  };
}
function applyParsed(data){
  const set=(id,value)=>{if(value!==undefined&&value!==null)document.getElementById(id).value=value};
  set('room_type',data.room_type);set('material',data.material);
  if(data.door_system) set('door_system',data.door_system);
  set('special_wishes',data.special_wishes);
  const o=data.overall||{};
  for(const key of Object.keys(o)){const el=document.getElementById('o_'+key);if(el)el.value=o[key]}
  replaceRows(data.modules||[]);
}
async function parseText(){
  const error=document.getElementById('error');error.textContent='';
  const text=document.getElementById('order_text').value;
  try{
    const response=await fetch('/api/sales/parse-text',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});
    const data=await response.json();
    if(!response.ok)throw new Error(data.detail||JSON.stringify(data));
    applyParsed(data);
    document.getElementById('status').textContent='Текст разобран. Проверьте параметры и нажмите «Рассчитать 3 варианта».';
  }catch(err){error.textContent=err.message||String(err)}
}
async function buildFromOverall(){
  const error=document.getElementById('error');error.textContent='';
  try{
    const response=await fetch('/api/sales/params',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(overallPayload())});
    const data=await response.json();
    if(!response.ok)throw new Error(data.detail||JSON.stringify(data));
    replaceRows(data.modules||[]);
    document.getElementById('status').textContent='Модули собраны по габаритам. Полки и назначения будут предложены по правилам компании.';
  }catch(err){error.textContent=err.message||String(err)}
}
function startVoiceInput(){
  const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!Recognition){document.getElementById('voiceHint').textContent='Голосовой ввод недоступен в этом браузере — введите текст вручную.';return}
  const recognition=new Recognition();recognition.lang='ru-RU';recognition.interimResults=false;
  recognition.onresult=event=>{document.getElementById('order_text').value=event.results[0][0].transcript};
  recognition.onerror=event=>{document.getElementById('voiceHint').textContent='Голосовой ввод: '+event.error};
  document.getElementById('voiceHint').textContent='Слушаю…';
  recognition.start();
}
async function submitOrder(){
  const error=document.getElementById('error'); error.textContent='';
  const button=document.getElementById('submitBtn'); button.disabled=true;
  try{
    const payload={...overallPayload(), modules:collect()};
    const response=await fetch('/api/sales/quote',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data=await response.json();
    if(!response.ok) throw new Error(data.detail||JSON.stringify(data));
    const elapsed=Math.round((performance.now()-started)/1000);
    clearInterval(timerHandle);
    document.getElementById('timer').textContent=elapsed;
    document.getElementById('status').textContent=`Готово за ${elapsed} с. Таймер заполнения остановлен.`;
    render(data);
  }catch(err){error.textContent=err.message||String(err)}finally{button.disabled=false}
}
function loadHandoff(){
  let raw=null;
  try{raw=sessionStorage.getItem('salesDraftModules');}catch(err){return false}
  if(!raw)return false;
  try{
    const data=JSON.parse(raw);
    if(!Array.isArray(data.modules)||!data.modules.length)return false;
    replaceRows(data.modules);
    try{sessionStorage.removeItem('salesDraftModules');}catch(err){}
    document.getElementById('status').textContent='Состав передан из распознавания. Проверьте размеры и нажмите «Рассчитать 3 варианта».';
    return true;
  }catch(err){return false}
}
let lastResult=null;
function esc(value){
  return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function money(value){return Number(value||0).toLocaleString('ru-RU')}
function render(data){
  lastResult=data;
  const root=document.getElementById('results'); root.innerHTML='';
  for(const key of ['standard','premium','vip']){
    const v=data.variants[key];
    const card=document.createElement('div'); card.className='card';
    const proposal=(v.modules||[]).map(m=>{
      const p=m.filling_proposal||{};
      const fronts=Array.isArray(m.fronts)?m.fronts:[];
      return `<li><b>${esc(m.id)}</b> · ${esc(m.kind)} · ${esc(m.width_mm)}×${esc(m.height_mm)}×${esc(m.depth_mm)} мм — назначение: ${esc(p.purpose||'не предложено')}; полок: ${esc(p.shelves??'—')}; фасадов: ${fronts.length}</li>`;
    }).join('');
    const rows=(v.lines||[]).map(line=>`<tr>
      <td>${esc(line.name)}</td>
      <td style="white-space:nowrap">${esc(line.quantity)} ${esc(line.unit)}</td>
      <td>${money(line.unit_price)}</td>
      <td>${money(line.amount)}</td>
      <td>${esc(line.sku||line.price_source||'')}</td>
    </tr>`).join('');
    card.innerHTML=`<h3>${v.label}</h3>
      <p>Себестоимость: <b>${money(v.cost_price)} ₽</b><br>
      Наличные: ${money(v.final_cash)} ₽<br>
      Безнал: ${money(v.final_noncash)} ₽<br>
      Строк закупки: ${v.lines.length}; missing: ${v.missing_prices.length}<br>
      Сумма строк: ${money(v.line_total)} ₽; ${v.lines_match?'сходится':'не сходится'}<br>
      Материалы из прайса: ${Object.entries(v.materials_used||{}).map(([k,x])=>`${k}: ${x.name} (${x.price} ₽/${x.unit})`).join('; ')}</p>
      <details><summary>Предложенное рациональное наполнение (${(v.modules||[]).length} модулей)</summary>
        <ul style="font-size:12px;line-height:1.5">${proposal}</ul></details>
      <details><summary>Закупочная спецификация (${v.lines.length} строк)</summary>
        <table style="font-size:11px"><thead><tr><th>Позиция</th><th>Кол-во</th><th>Цена</th><th>Сумма</th><th>Артикул</th></tr></thead>
        <tbody>${rows}</tbody></table></details>
      <p class="muted">Предварительный расчёт. КП не утверждено.<br>Нерешённые требования: ${v.unresolved.length}</p>`;
    root.appendChild(card);
  }
  const actions=document.createElement('div');
  actions.style.gridColumn='1 / -1';
  actions.innerHTML='<button type="button" class="primary" onclick="openPreliminaryKP()">Открыть клиентское КП (3 варианта)</button> '
    + '<button type="button" onclick="openInternalEstimate()">Открыть внутреннюю смету</button>';
  root.appendChild(actions);
}
async function openPreliminaryKP(){
  const error=document.getElementById('error'); error.textContent='';
  try{
    const payload={...overallPayload(), modules:collect()};
    const response=await fetch('/api/sales/kp',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const html=await response.text();
    if(!response.ok) throw new Error(html||'Не удалось сформировать КП');
    const w=window.open('','_blank');
    if(w){w.document.open();w.document.write(html);w.document.close();}
  }catch(err){error.textContent=err.message||String(err)}
}
async function openInternalEstimate(){
  const error=document.getElementById('error'); error.textContent='';
  try{
    const payload={...overallPayload(), modules:collect()};
    const response=await fetch('/api/sales/estimate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const html=await response.text();
    if(!response.ok) throw new Error(html||'Не удалось сформировать внутреннюю смету');
    const w=window.open('','_blank');
    if(w){w.document.open();w.document.write(html);w.document.close();}
  }catch(err){error.textContent=err.message||String(err)}
}
if(!loadHandoff()) addRow({type:'lower_base',width:600,height:820,depth:560,doors:2,drawers:0,shelves:1});
</script>
</body>
</html>"""
