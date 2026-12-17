"""
Главный расчётный движок.

Связывает все компоненты расчёта:
- Деталировка модулей
- ЛДСП (sheet_calc)
- Кромка (edge_calc)
- Фасады
- Фурнитура (hardware_calc)
- Стекло (glass_calc)
- Финальная смета (cost_calc)
"""

import logging
import math
import os
import re
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from app.domain.bom import ModuleBOM, build_bom
from app.domain.cost_lines import CostLine, build_cost_lines
from app.domain.nesting import NestingResult, nest_bom, nest_parts_guillotine
from app.domain.parts import edge_totals, material_group, parts_area_by_group
from app.domain.purchase import PurchaseList, build_purchase_list
from app.services.cost_calc import CostBreakdown, DiscountInfo, calculate_cost
from app.services.edge_calc import EdgeCalculation
from app.services.glass_calc import GlassCalculation, calculate_glass_for_modules
from app.services.hardware_calc import DEFAULT_HINGE_BRAND, HardwareCalculation
from app.services.sheet_calc import SheetCalculation

logger = logging.getLogger(__name__)


@dataclass
class CalculationResult:
    """Полный результат расчёта."""
    # Компоненты стоимости
    material_cost: float = 0
    edge_cost: float = 0
    facade_cost: float = 0
    hardware_cost: float = 0
    glass_cost: float = 0
    lighting_cost: float = 0
    countertop_cost: float = 0
    accessories_cost: float = 0
    subcontractor_cost: float = 0
    fastener_cost: float = 0

    # Полные строки себестоимости (P0-02): что именно и по какой цене
    lines: list[CostLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_prices: list[str] = field(default_factory=list)
    can_issue_kp: bool = True

    # S5-01/S5-03: деталировка и заготовка раскроя (сохраняются в quote)
    bom: list[ModuleBOM] = field(default_factory=list)
    nesting: NestingResult | None = None
    # Этап 3: Part-раскрой и кромка по физическим деталям
    parts_nesting: NestingResult | None = None
    facade_nesting: NestingResult | None = None
    parts_area_m2: float = 0.0
    parts_edge_totals: dict[str, float] = field(default_factory=dict)
    purchase: PurchaseList | None = None
    # CORE-01: текстура ЛДСП запрещает поворот деталей при раскрое.
    grain_locked: bool = False
    # REC-01/этап 4: конструктивная полнота и блокирующие причины.
    completeness: dict[str, Any] = field(default_factory=dict)
    blocking_reasons: list[str] = field(default_factory=list)

    # P1-10: снимок цен и коэффициентов, по которому посчитан результат.
    price_book: dict[str, float] = field(default_factory=dict)
    policy: dict[str, float] = field(default_factory=dict)

    # Количества прочих позиций из quantity_calc (для показа в смете)
    hdf_sheets: int = 0
    led_strip_m: float = 0
    gola_vertical_m: float = 0
    gola_horizontal_m: float = 0
    countertop_length_m: float = 0

    # Детальные расчёты
    sheets_calc: SheetCalculation = None
    edge_calc: EdgeCalculation = None
    hardware_calc: HardwareCalculation = None
    glass_calc: GlassCalculation = None
    cost_breakdown: CostBreakdown = None

    # Финальные цены
    total_cash: float = 0
    total_noncash: float = 0

    def __post_init__(self):
        if self.sheets_calc is None:
            self.sheets_calc = SheetCalculation()
        if self.edge_calc is None:
            self.edge_calc = EdgeCalculation()
        if self.hardware_calc is None:
            self.hardware_calc = HardwareCalculation()
        if self.glass_calc is None:
            self.glass_calc = GlassCalculation()
        if self.cost_breakdown is None:
            self.cost_breakdown = CostBreakdown()


def _part_bom_pricing_enabled() -> bool:
    """Этап 3: считать листы по Part, а не по старым линиям BOM."""
    return os.getenv("PART_BOM_PRICING", "1").strip() == "1"


def _part_bom_edge_enabled() -> bool:
    """Этап 3: кромка по Part. Отдельный флаг, пока правила не совпали."""
    return os.getenv("PART_BOM_EDGE", "1").strip() == "1"


def _sheet_identity(item: Any) -> tuple[Any, ...] | None:
    """Идентичность листового материала: бренд, декор, толщина, формат, цена.

    Общий раскрой допустим только для действительно одного и того же листа.
    Название позиции прайса может отличаться служебной припиской «(фасады)»,
    поэтому декор нормализуется, а не сравнивается строка целиком.
    """
    if not isinstance(item, dict):
        return None
    unit = str(item.get("price_unit") or item.get("unit") or "").strip().lower()
    if unit not in {"лист", "лист."}:
        return None
    brand = str(item.get("brand") or "").strip().casefold()
    name = str(item.get("name") or "").strip().casefold()
    decor = name.replace(brand, " ") if brand else name
    decor = re.sub(r"\(?\s*фасад[а-я]*\s*\)?", " ", decor)
    decor = re.sub(r"\b(лдсп|лмдф|мдф|плита|лист)\b", " ", decor)
    decor = re.sub(r"[^a-zа-яё0-9]+", " ", decor).strip()

    def number(key: str) -> float:
        try:
            return round(float(item.get(key) or 0), 4)
        except (TypeError, ValueError):
            return 0.0

    return (
        brand,
        decor,
        number("thickness_mm"),
        number("sheet_width_mm"),
        number("sheet_height_mm"),
        number("price"),
    )


def _shared_ldsp_facade_material(selected_materials: dict[str, Any]) -> str | None:
    """Материал фасадов, если это тот же листовой ЛДСП, что и корпус.

    Такие фасады не должны считаться отдельным листом МДФ: они входят в
    общий раскрой ЛДСП и отдельной строкой закупки не тарифицируются.
    Сравниваются не только название, но и бренд/декор, толщина, формат листа
    и цена: разные декоры, толщины или форматы в один раскрой не смешиваются.
    """
    ldsp = (selected_materials or {}).get("ldsp")
    facades = (selected_materials or {}).get("facades")
    if not isinstance(ldsp, dict) or not isinstance(facades, dict):
        return None
    if (
        ldsp.get("id") is not None
        and ldsp.get("id") == facades.get("id")
        and str(facades.get("price_unit") or facades.get("unit") or "")
        .strip().lower() in {"лист", "лист."}
    ):
        return "ЛДСП"
    identity = _sheet_identity(ldsp)
    if identity is None or identity != _sheet_identity(facades):
        return None
    if material_group(str(facades.get("name") or "")) == "ЛДСП":
        return "ЛДСП"
    # Позиция прайса может называться просто «ТОМЛЕСДРЕВ белый» — без слова
    # «ЛДСП». Совпадающая идентичность листа достаточна для общего раскроя.
    return "ЛДСП"


def _modules_with_facade_material(
    modules: list[dict], material: str | None,
) -> list[dict]:
    if not material:
        return modules
    result = []
    for module in modules:
        fronts = module.get("sales_fronts") or []
        has_glass = any(
            isinstance(front, dict)
            and str(front.get("material") or "").lower() in {"glass", "стекло"}
            for front in fronts
        )
        facades = module.get("facades")
        count = int(facades.get("count") or 0) if isinstance(facades, dict) else 0
        if not fronts or has_glass or count <= 0:
            result.append(module)
            continue
        copy = deepcopy(module)
        copy["facades"] = {**facades, "material": material}
        result.append(copy)
    return result


def _purchase_prices(
    selected_materials: dict[str, Any],
    price_book: dict[str, float],
) -> dict[str, float]:
    prices: dict[str, float] = {}
    ldsp = selected_materials.get("ldsp") or {}
    if isinstance(ldsp, dict) and ldsp.get("price"):
        prices["Лист ЛДСП"] = float(ldsp["price"])
    edge = selected_materials.get("edge") or {}
    if isinstance(edge, list):
        edge = edge[0] if edge else {}
    if isinstance(edge, dict) and edge.get("price"):
        thickness = float(edge.get("thickness_mm") or 0.8)
        prices[f"Кромка {thickness:g} мм"] = float(edge["price"])
    book = price_book or {}
    if book.get("hdf"):
        prices["Лист ХДФ"] = float(book["hdf"])
    if book.get("mdf_sheet"):
        prices["Лист МДФ"] = float(book["mdf_sheet"])
    facades = selected_materials.get("facades") or {}
    if isinstance(facades, dict) and facades.get("price"):
        prices["Фасады"] = float(facades["price"])
    for key, thickness in (("edge_0.4", 0.4), ("edge_2", 2.0)):
        if book.get(key):
            prices[f"Кромка {thickness:g} мм"] = float(book[key])
    return prices


def _apply_nesting_sheets(
    quantities,
    nesting: NestingResult,
    reserve_rate: float = 0.0,
    sheet_area_m2: float = 0.0,
) -> None:
    """P1-16: количество листов ЛДСП для цены — по занятой площади раскроя.

    Решение собственника 17.11.2026: берём занятую деталями площадь по раскрою,
    умножаем на 1,3 (запас 30 %) и делим на площадь листа, округляя ВВЕРХ.
    Пример: занято 40 % листа → 0,4 × 1,3 = 0,52 → 1 лист.

    Если раскрой не смог разместить ЛДСП-деталь (габарит больше листа),
    остаёмся на расчёте по площади и предупреждаем.
    """
    unplaced_ldsp = [
        item for item in nesting.unplaced if item.get("material") == "ЛДСП"
    ]
    if unplaced_ldsp:
        quantities.warnings.append(
            "Раскрой: часть деталей ЛДСП не размещена на листе — "
            "листы посчитаны по площади"
        )
        return
    used_m2 = sum(
        layout.used_area_m2
        for layout in nesting.layouts
        if layout.material == "ЛДСП"
    )
    if used_m2 <= 0 or sheet_area_m2 <= 0:
        quantities.ldsp_sheets = 0
        return
    with_reserve = used_m2 * (1 + max(0.0, float(reserve_rate or 0.0)))
    area_sheets = math.ceil(with_reserve / sheet_area_m2)
    # Лист, который раскрой занял хотя бы частично, всё равно покупается целым:
    # если из остатка деталей не выходит, доля листа не экономит деньги.
    touched_sheets = len(
        [layout for layout in nesting.layouts if layout.material == "ЛДСП"]
    )
    quantities.ldsp_sheets = max(area_sheets, touched_sheets, 1)


def calculate_full_cost(
    modules: list[dict],
    selected_materials: dict[str, Any],
    selected_hardware: dict[str, Any],
    glass_items: list[dict],
    discount_info: DiscountInfo | None = None,
    settings: dict | None = None,
    zone_type: str | None = None,
    price_book: dict[str, float] | None = None,
    has_spec: bool = False,
    options: dict | None = None,
) -> CalculationResult:
    """
    Полный расчёт стоимости заказа.

    Args:
        modules: список модулей с деталями
        selected_materials: выбранные материалы {"ldsp": {...}, "facades": {...}}
        selected_hardware: выбранная фурнитура {"hinges": {...}, "drawers": {...}}
        glass_items: элементы стекла
        discount_info: информация о скидках/наценках
        settings: настройки расчёта (коэффициенты)

    Returns:
        CalculationResult с полной разбивкой
    """
    result = CalculationResult()

    # P1-09: единая политика коэффициентов (CalcSettings → config), без
    # третьей копии чисел в этом файле.
    from app.services.pricing_policy import coerce_policy

    policy = coerce_policy(settings)
    from app.services.price_book import apply_price_fallbacks

    price_book = apply_price_fallbacks(price_book)

    # 2. ЕДИНЫЙ ИСТОЧНИК ПРАВДЫ: количество ДСП и фурнитуры считает quantity_calc
    #    (та же логика, что в Excel: запас на раскрой, экономия смежных стенок,
    #    ручки, направляющие). Цены по-прежнему из прайса (selected_*).
    from app.services.quantity_calc import calculate_quantities
    hinge_brand = DEFAULT_HINGE_BRAND
    _hw_cfg = (selected_hardware or {}).get("hinges")
    if isinstance(_hw_cfg, dict) and _hw_cfg.get("brand"):
        hinge_brand = str(_hw_cfg["brand"])
    recognized = [_dict_to_recognized_module(m) for m in modules]
    material_names = _extract_material_names(selected_materials)
    ldsp_name = _extract_ldsp_name(selected_materials)
    drawer_system = _drawer_system_from_selection(selected_hardware)
    handle_mode = _handle_mode_from_selection(selected_hardware)
    if (options or {}).get("gola"):
        handle_mode = "gola"
    if not zone_type:
        zone_type = _infer_zone_type(modules)
    quantities = calculate_quantities(
        recognized,
        "",
        material_names,
        ldsp_name=ldsp_name,
        drawer_system=drawer_system,
        handle_mode=handle_mode,
        zone_type=zone_type,
        hinge_brand=hinge_brand,
        has_spec=has_spec,
        # P1-02: платные автопозиции — только по явному выбору оператора,
        # а не молча по умолчанию (раньше +36 366 ₽ на кухню).
        auto_accessories=bool((options or {}).get("accessories")),
        auto_drawers=False,
        auto_led=bool((options or {}).get("led")),
        auto_gola=bool((options or {}).get("gola")),
        gola_vertical_only=bool((options or {}).get("gola_vertical_only")),
        gola_horizontal_only=bool((options or {}).get("gola_horizontal_only")),
        metal_frame=bool((options or {}).get("metal_frame")),
        internal_drawers=int((options or {}).get("internal_drawers") or 0),
    )
    # Явные опции менеджера: не включают весь автокомплект, но добавляют
    # конкретную позицию. Нужны для заказов, где сушка/лоток заказаны
    # отдельно, а гигиенический поддон не нужен.
    for option, attribute in (
        ("cutlery_tray", "cutlery_tray_count"),
        ("drying_rack", "drying_rack_count"),
        ("hygienic_mat", "hygienic_mat_count"),
    ):
        if (options or {}).get(option) and not has_spec:
            setattr(
                quantities, attribute,
                max(getattr(quantities, attribute, 0), 1),
            )

    # total_sheets/total_area_m2 заполняются после раскроя (п.4): цена ЛДСП
    # теперь берётся из раскроя, а не из площади × 1,3 (P1-16).

    # Количества прочих позиций (ХДФ, подсветка, GOLA, столешница) — для показа в смете
    result.hdf_sheets = quantities.hdf_sheets
    result.led_strip_m = quantities.led_strip_m
    result.gola_vertical_m = quantities.gola_vertical_m
    result.gola_horizontal_m = quantities.gola_horizontal_m
    result.countertop_length_m = quantities.countertop_length_m

    # 3. Расчёт стекла.
    # P1-19: если размеры стекла не переданы, но у модулей есть
    # has_glass/фасады — стекло считается по геометрии дверей, а не 0 ₽.
    glass_items = list(glass_items or [])
    if not glass_items:
        glass_items = _derive_glass_items(modules)
    modules_with_glass = _add_glass_to_modules(modules, glass_items)
    result.glass_calc = calculate_glass_for_modules(modules_with_glass)
    result.glass_cost = float(result.glass_calc.total_cost or 0)

    # 4. Раскрой ДО себестоимости: P1-16 — листы ЛДСП в цену берутся из
    # раскроя, а не из «площадь × 1,3». BOM и nesting строятся по тем же
    # модулям, что и количества, поэтому цена и производственные данные
    # больше не расходятся.
    from app.services.quantity_calc import SHEET_LDSP_BY_BRAND

    shared_ldsp_facades = _shared_ldsp_facade_material(selected_materials)
    geometry_modules = _modules_with_facade_material(modules, shared_ldsp_facades)
    result.bom = build_bom(geometry_modules)
    # CORE-01: декор/артикул и текстура попадают в физические детали, чтобы
    # совместный раскрой не смешивал разные декоры и не крутил текстуру.
    result.grain_locked = str(quantities.ldsp_material or "") == "текстура"
    ldsp_sheet = SHEET_LDSP_BY_BRAND.get(
        quantities.ldsp_brand, SHEET_LDSP_BY_BRAND["default"]
    )
    ldsp_value = (selected_materials or {}).get("ldsp")
    ldsp_id = ""
    if isinstance(ldsp_value, dict):
        ldsp_id = str(ldsp_value.get("id") or "")
    elif isinstance(ldsp_value, list) and ldsp_value and isinstance(ldsp_value[0], dict):
        ldsp_id = str(ldsp_value[0].get("id") or "")
    for module_bom in result.bom:
        for part in module_bom.parts:
            if material_group(part.material) == "ЛДСП":
                part.decor = str(ldsp_name or "")
                part.material_id = ldsp_id
                part.sheet_format = (
                    f"{ldsp_sheet['width_mm']}x{ldsp_sheet['height_mm']}"
                )
    result.nesting = nest_bom(
        result.bom,
        sheet_sizes={"ЛДСП": (ldsp_sheet["width_mm"], ldsp_sheet["height_mm"])},
        # Направление рисунка: у текстурного ЛДСП детали не крутим.
        grain_locked=result.grain_locked,
    )

    # Этап 3: параллельный Part-раскрой. Цену пока не меняет — нужен для
    # сверки и для перехода на детали без изменения финансовых ставок.
    all_parts = [part for module_bom in result.bom for part in module_bom.parts]
    result.parts_area_m2 = round(
        sum(parts_area_by_group(all_parts).values()), 3
    )
    result.parts_edge_totals = edge_totals(all_parts, reserve_rate=1.3)
    ldsp_parts = [
        part for part in all_parts if material_group(part.material) == "ЛДСП"
    ]
    result.parts_nesting = nest_parts_guillotine(
        ldsp_parts,
        sheet_sizes={"ЛДСП": (ldsp_sheet["width_mm"], ldsp_sheet["height_mm"])},
        grain_locked=result.grain_locked,
    )
    from app.services.sales_facade_purchase import plan_sales_facade_sheets

    facade_selection = (selected_materials or {}).get("facades")
    facade_plan = (
        None
        if shared_ldsp_facades
        else plan_sales_facade_sheets(modules, facade_selection)
    )
    if facade_plan is not None:
        result.facade_nesting = facade_plan.nesting
        if not facade_plan.issues and abs(
            facade_plan.nesting.used_area_m2 - quantities.facades_area_m2
        ) > 0.002:
            facade_plan.issues.append(
                "Листовые фасады: площадь раскроя не совпадает с расчётной площадью"
            )
    result.purchase = build_purchase_list(
        result.parts_nesting,
        result.parts_edge_totals,
        prices=_purchase_prices(selected_materials, price_book),
        hdf_sheets=quantities.hdf_sheets,
        mdf_sheets=quantities.mdf_sheets,
        facades_area_m2=0.0 if shared_ldsp_facades else quantities.facades_area_m2,
    )
    if shared_ldsp_facades and result.purchase is not None:
        result.purchase.lines = [
            line for line in result.purchase.lines
            if line.name not in {"Фасады", "Лист МДФ"}
        ]
    if facade_plan is not None:
        result.purchase.lines = [
            line for line in result.purchase.lines
            if line.name not in {"Фасады", "Лист МДФ"}
        ]
        if isinstance(facade_selection, dict):
            price = facade_selection.get("price", facade_selection.get("unit_price"))
            result.purchase.add(
                "Лист фасадного материала", "лист", facade_plan.nesting.sheets_count,
                "sales_facade_nesting", float(price or 0),
            )
    _apply_nesting_sheets(
        quantities,
        (
            result.parts_nesting
            if _part_bom_pricing_enabled() and result.parts_nesting
            else result.nesting
        ),
        reserve_rate=policy.sheet_reserve_rate,
        sheet_area_m2=(
            ldsp_sheet["width_mm"] * ldsp_sheet["height_mm"] / 1_000_000
        ),
    )
    if _part_bom_edge_enabled():
        quantities.edge_08_m = round(result.parts_edge_totals.get("0.8", 0))
        quantities.edge_04_m = round(result.parts_edge_totals.get("0.4", 0))
        quantities.edge_2_m = round(result.parts_edge_totals.get("2", 0))
        quantities.edge_mdf_1mm_m = round(
            result.parts_edge_totals.get("1.0", 0)
        )
    result.sheets_calc.total_sheets = quantities.ldsp_sheets
    result.sheets_calc.total_area_m2 = round(quantities.ldsp_area_m2, 3)
    if (options or {}).get("edge_round_m"):
        for field_name in (
            "edge_04_m", "edge_08_m", "edge_2_m", "edge_mdf_1mm_m",
        ):
            value = float(getattr(quantities, field_name, 0.0) or 0.0)
            if value > 0:
                setattr(quantities, field_name, float(math.ceil(value)))
    if (options or {}).get("led_round_coil") and quantities.led_strip_m > 0:
        # Закупочная единица LED-ленты — бухта 5 м.
        quantities.led_strip_m = float(math.ceil(quantities.led_strip_m / 5) * 5)

    # 5. Полный CostBreakdown: каждая позиция — строка с ценой и источником
    # (P0-02). Кромка берётся из quantities, edge_calc больше не участвует.
    cost_materials = selected_materials
    if shared_ldsp_facades:
        cost_materials = {
            key: value for key, value in selected_materials.items()
            if key != "facades"
        }
    lines_result = build_cost_lines(
        quantities,
        cost_materials or {},
        selected_hardware or {},
        price_book=price_book,
        glass_calc=result.glass_calc,
        glass_items=glass_items,
        facade_sheet_count=(facade_plan.nesting.sheets_count if facade_plan is not None else None),
        facade_sheet_issues=(facade_plan.issues if facade_plan is not None else None),
        facade_included_in_ldsp=bool(shared_ldsp_facades),
    )
    sales_purchase = (options or {}).get("sales_purchase")
    sales_glass_replaced = False
    if isinstance(sales_purchase, dict):
        replace_kinds = {
            str(kind) for kind in (sales_purchase.get("replace_kinds") or [])
        }
        if sales_purchase.get("replace_all"):
            lines_result.lines = []
            sales_glass_replaced = True
        elif replace_kinds:
            lines_result.lines = [
                line for line in lines_result.lines
                if line.kind not in replace_kinds
            ]
            sales_glass_replaced = "glass" in replace_kinds
        for spec in sales_purchase.get("extra_lines") or []:
            if not isinstance(spec, dict):
                continue
            quantity = float(spec.get("quantity") or 0.0)
            if quantity <= 0:
                continue
            unit_price = float(
                spec.get("unit_price", spec.get("price", 0.0)) or 0.0
            )
            lines_result.lines.append(CostLine(
                kind=str(spec.get("kind") or "other"),
                name=str(spec.get("name") or ""),
                quantity=quantity,
                unit=str(spec.get("unit") or "шт"),
                unit_price=unit_price,
                amount=round(quantity * unit_price, 2),
                price_source=str(spec.get("price_source") or "archive"),
                note=str(spec.get("note") or ""),
                field=spec.get("field"),
                sku=str(spec.get("sku") or ""),
                price_item_id=(
                    spec.get("price_item_id")
                    if isinstance(spec.get("price_item_id"), int) else None
                ),
                purchase_unit=str(spec.get("purchase_unit") or spec.get("unit") or "шт"),
                purchase_quantity=quantity,
            ))
        lines_result.missing = [
            f"{line.name} ({line.quantity:g} {line.unit})"
            for line in lines_result.lines
            if line.price_source == "missing" or line.unit_price <= 0
        ]
        lines_result.handles_missing = any(
            line.kind == "handle" and line.price_source == "missing"
            for line in lines_result.lines
        )
        result.purchase = PurchaseList()
        for line in lines_result.lines:
            result.purchase.add(
                line.name, line.unit, line.quantity,
                line.price_source, line.unit_price,
            )
    result.lines = lines_result.lines
    result.warnings = list(quantities.warnings) + list(lines_result.warnings)
    result.missing_prices = list(lines_result.missing)
    result.can_issue_kp = lines_result.can_issue_kp
    if isinstance(sales_purchase, dict):
        reason = "Ручная замена закупочных строк: только диагностический расчёт"
        result.can_issue_kp = False
        result.blocking_reasons.append(reason)
        result.warnings.append(reason)
    if result.missing_prices:
        result.blocking_reasons.extend(result.missing_prices)
    result.price_book = dict(price_book or {})
    result.policy = dict(policy.as_dict())
    # P1-17: тип фасада не выбран — КП не выпускаем до явного выбора.
    if any("Тип фасада не выбран" in warning for warning in quantities.warnings):
        result.can_issue_kp = False
    # Этап 6: черновая финансовая политика не выпускает КП.
    if policy.policy_status != "approved":
        result.warnings.append(
            f"Финансовая политика не утверждена: {policy.policy_status}"
        )
        result.can_issue_kp = False
    # Production readiness: версия политики должна существовать в реестре и
    # коэффициенты — совпадать с утверждённой записью. Иначе КП блокируется:
    # «тихое» изменение PROFIT_RATE без новой версии недопустимо.
    from app.services.financial_policy import policy_compliance_issues

    compliance = policy_compliance_issues(policy)
    if compliance:
        result.warnings.extend(compliance)
        result.can_issue_kp = False

    # Этап 4: конструктивная полнота (петли/ручки/ящики/стенка) и раскрой.
    from app.services.completeness import check_modules

    hardware_for_check = dict(selected_hardware or {})
    result.completeness = check_modules(modules, hardware_for_check)
    for issue in result.completeness.get("issues", []):
        if issue.get("severity") != "blocking":
            continue
        message = str(issue.get("message") or "неполная конструкция")
        result.blocking_reasons.append(message)
        result.warnings.append(message)
        result.can_issue_kp = False

    # Глубина 0 допустима только для предварительной оценки: без неё нельзя
    # утверждать КП (габарит и раскрой не подтверждены).
    unknown_depth = [
        module for module in modules
        if float(module.get("depth") or module.get("depth_mm") or 0) == 0
    ]
    if unknown_depth:
        reason = (
            "Глубина модуля не подтверждена: предварительная оценка, "
            "утверждение КП запрещено"
        )
        result.blocking_reasons.append(reason)
        result.warnings.append(reason)
        result.can_issue_kp = False

    unplaced = list(
        (result.parts_nesting.unplaced if result.parts_nesting else []) or []
    ) + list((result.nesting.unplaced if result.nesting else []) or [])
    if unplaced:
        message = (
            f"Раскрой: {len(unplaced)} деталей не размещены на листах — "
            "выпуск КП запрещён"
        )
        result.blocking_reasons.append(message)
        result.warnings.append(message)
        result.can_issue_kp = False

    invalid_parts = [
        part for part in all_parts
        if int(part.width_mm) <= 0 or int(part.height_mm) <= 0
    ]
    if invalid_parts:
        message = f"Недопустимая геометрия деталей: {len(invalid_parts)}"
        result.blocking_reasons.append(message)
        result.warnings.append(message)
        result.can_issue_kp = False

    totals = lines_result.sum_by_kind()
    result.material_cost = round(totals.get("ldsp", 0.0) + totals.get("hdf", 0.0), 2)
    result.edge_cost = round(totals.get("edge", 0.0), 2)
    result.facade_cost = round(totals.get("facade", 0.0), 2)
    result.hardware_cost = round(
        totals.get("hinge", 0.0) + totals.get("drawer", 0.0)
        + totals.get("handle", 0.0) + totals.get("drawer_internal", 0.0)
        + totals.get("push_open", 0.0) + totals.get("lift", 0.0),
        2,
    )
    result.glass_cost = round(
        totals.get("glass", 0.0 if sales_glass_replaced else result.glass_cost),
        2,
    )
    result.lighting_cost = round(totals.get("led", 0.0), 2)
    result.countertop_cost = round(totals.get("countertop", 0.0), 2)
    # P1-09: штанги, сушки, лотки, бутылочницы, гигиенические поддоны —
    # теперь входят в себестоимость, а не «есть только в Excel».
    result.accessories_cost = round(
        totals.get("gola", 0.0)
        + totals.get("rod", 0.0)
        + totals.get("bottle_holder", 0.0)
        + totals.get("cutlery_tray", 0.0)
        + totals.get("drying_rack", 0.0)
        + totals.get("hygienic_mat", 0.0)
        + totals.get("aluminum_frame", 0.0)
        + totals.get("metal_frame", 0.0),
        2,
    )
    result.fastener_cost = round(totals.get("fastener", 0.0), 2)
    result.subcontractor_cost = 0.0

    # Детальные расчёты — для совместимости со старым отображением.
    result.edge_calc = EdgeCalculation(total_cost=result.edge_cost)
    result.edge_calc.breakdown = {
        line.name: {"length_m": line.quantity, "cost": line.amount}
        for line in result.lines
        if line.kind == "edge"
    }
    result.hardware_calc = HardwareCalculation()
    result.hardware_calc.hinges_total = quantities.hinges_count
    result.hardware_calc.drawers_total = quantities.drawers_count
    result.hardware_calc.handles_total = quantities.handles_count
    result.hardware_calc.total_cost = result.hardware_cost
    result.hardware_calc.breakdown = {
        "hinges": {"total_hinges": quantities.hinges_count,
                   "cost": totals.get("hinge", 0.0)},
        "drawers": {"total_drawers": quantities.drawers_count,
                    "cost": totals.get("drawer", 0.0)},
        "handles": {"total_handles": quantities.handles_count,
                    "cost": totals.get("handle", 0.0)},
    }

    # 7. Итоговый расчёт через cost_calc
    discount = discount_info or DiscountInfo()

    result.cost_breakdown = calculate_cost(
        material_cost=result.material_cost,
        edge_cost=result.edge_cost,
        facade_cost=result.facade_cost,
        hardware_cost=result.hardware_cost,
        glass_cost=result.glass_cost,
        lighting_cost=result.lighting_cost,
        countertop_cost=result.countertop_cost,
        accessories_cost=result.accessories_cost,
        subcontractor_cost=result.subcontractor_cost,
        fastener_cost=result.fastener_cost,
        # Коэффициенты
        manufacturing_rate=policy.manufacturing_rate,
        installation_rate=policy.installation_rate,
        design_rate=policy.design_rate,
        overhead_rate=policy.overhead_rate,
        risk_reserve_rate=getattr(policy, "risk_reserve_rate", 0.0),
        profit_rate=policy.profit_rate,
        tech_director_rate=policy.tech_director_rate,
        manager_rate=policy.manager_rate,
        designer_rate=policy.designer_rate,
        measurement_fee=policy.measurement_fee,
        delivery_fee=policy.delivery_fee,
        delivery_fee_client=policy.delivery_fee_client,
        noncash_markup=policy.noncash_markup,
        min_margin_rate=policy.min_margin_rate,
        # Скидки
        discount=discount
    )

    # P1-02: предупреждения финансовой формулы (например, «ниже полных
    # затрат») должны доходить до чата/КП, а не только лежать в breakdown.
    result.warnings.extend(result.cost_breakdown.warnings)
    if result.cost_breakdown.below_cost:
        result.can_issue_kp = False

    # Финальные цены
    result.total_cash = result.cost_breakdown.final_cash
    result.total_noncash = result.cost_breakdown.final_noncash

    return result


def _extract_material_prices(selected_materials: dict) -> dict[str, float]:
    """Извлекает цены на материалы из selected_materials."""
    prices = {}
    if "ldsp" in selected_materials:
        ldsp = selected_materials["ldsp"]
        if isinstance(ldsp, dict) and "price" in ldsp and ldsp["price"] is not None:
            prices[ldsp.get("name", "ldsp")] = float(ldsp["price"])
    return prices


def _extract_edge_prices(selected_materials: dict) -> dict[str, float]:
    """Извлекает цены на кромку."""
    prices = {}
    if "edge" in selected_materials:
        edge = selected_materials["edge"]
        if isinstance(edge, dict) and "price" in edge and edge["price"] is not None:
            # Определяем толщину из имени или используем по умолчанию
            name = edge.get("name", "").lower()
            thickness = "0.8"  # по умолчанию
            if "0.4" in name:
                thickness = "0.4"
            elif "2" in name or "hpl" in name:  # HPL часто 2мм
                thickness = "2"
            prices[thickness] = float(edge["price"])
    return prices


def _calculate_facades_cost(modules, selected_materials: dict) -> float:
    """Расчёт стоимости фасадов по НОРМАЛИЗОВАННЫМ модулям (RecognizedModule).

    Площадь одной двери считается по той же формуле, что в quantity_calc
    (зазор 3 мм по ширине на дверь и 4 мм по высоте), чтобы смета в чате и
    Excel не расходились. Модули без фасадов (кровать/стол/техника) пропускаются.
    """
    total_cost = 0

    # Цена фасадов из selected_materials
    facade_price_per_m2 = 0
    if "facades" in selected_materials:
        facades = selected_materials["facades"]
        if isinstance(facades, dict) and "price" in facades and facades["price"] is not None:
            facade_price_per_m2 = float(facades["price"])

    for module in modules:
        facades = getattr(module, "facades", None)
        if not isinstance(facades, dict) or facades.get("count", 0) <= 0:
            continue
        count = int(facades.get("count", 1) or 1)
        quantity = max(int(getattr(module, "quantity", 1) or 1), 1)
        width_mm = max(int(getattr(module, "width", 0) or 0) - 3 * count, 0)
        height_mm = max(int(getattr(module, "height", 0) or 0) - 4, 0)
        door_area_m2 = (width_mm / count / 1000) * (height_mm / 1000)
        total_cost += door_area_m2 * count * quantity * facade_price_per_m2

    return round(total_cost, 2)


def _extract_hinge_price(selected_hardware: dict) -> float:
    """Извлекает цену петель."""
    if "hinges" in selected_hardware:
        hinges = selected_hardware["hinges"]
        if isinstance(hinges, dict) and "price" in hinges and hinges["price"] is not None:
            return float(hinges["price"])
    return 0


def _extract_handle_price(selected_hardware: dict) -> float:
    """Извлекает цену ручки (опционально; если не задана — 0)."""
    hw = selected_hardware or {}
    handles = hw.get("handles")
    if isinstance(handles, dict) and handles.get("price") is not None:
        return float(handles["price"])
    if isinstance(handles, list) and handles and isinstance(handles[0], dict):
        return float(handles[0].get("price") or 0)
    return 0.0


def _drawer_system_from_selection(selected_hardware: dict) -> str | None:
    """Система ящиков по выбранной позиции (P1-06).

    `selected_hardware["drawers"]` — dict (UI) или список (старые данные).
    Имя позиции определяет и цену, и строку Excel; раньше выбор модели
    никак не влиял на `q.drawer_system` (всегда Tandembox).
    """
    if not isinstance(selected_hardware, dict):
        return None
    drawers = selected_hardware.get("drawers")
    name = ""
    if isinstance(drawers, dict):
        name = str(drawers.get("name") or "")
    elif isinstance(drawers, list) and drawers and isinstance(drawers[0], dict):
        name = str(drawers[0].get("name") or "")
    upper = name.upper()
    if "LEGRABOX" in upper:
        return "Legrabox"
    if "TANDEMBOX" in upper:
        return "Tandembox"
    if "BOYARD" in upper or "СТАРТ" in upper or "START" in upper:
        return "Boyard Start"
    return None


def _handle_mode_from_selection(selected_hardware: dict) -> str:
    """Способ открывания из выбора оператора (P1-07): handles/gola/push/lift."""
    if not isinstance(selected_hardware, dict):
        return "handles"
    mode = str(selected_hardware.get("handle_mode") or "handles").strip().lower()
    return mode if mode in {"handles", "gola", "push", "lift"} else "handles"


def _extract_ldsp_name(selected_materials: dict) -> str | None:
    """Имя выбранной позиции ЛДСП (P1-08).

    Бренд и формат листа определяются только по ней: раньше в объединённый
    список попадала кромка, и «кромка EGGER» подменяла бренд ЛДСП SLOTEX.
    """
    if not isinstance(selected_materials, dict):
        return None
    value = selected_materials.get("ldsp")
    if isinstance(value, dict):
        name = value.get("name")
        return str(name) if name else None
    if isinstance(value, list) and value and isinstance(value[0], dict):
        name = value[0].get("name")
        return str(name) if name else None
    return None


def _extract_material_names(selected_materials: dict) -> list:
    """Имена материалов для определения типа фасада/стекла.

    P1-08: кромка сюда НЕ входит — «Кромка ПВХ» ошибочно делала все фасады
    ПВХ, а бренд кромки подменял бренд ЛДСП. Для бренда ЛДСП есть отдельный
    `_extract_ldsp_name`.
    """
    names = []
    if not isinstance(selected_materials, dict):
        return names
    for key in ("ldsp", "facades"):
        v = selected_materials.get(key)
        if isinstance(v, dict) and v.get("name"):
            names.append(str(v["name"]))
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]))
    return names


def _dict_to_recognized_module(m: dict):
    """Словарь модуля (из БД / распознавания / ручного ввода) → RecognizedModule.

    В проекте исторически живут ДВЕ схемы модуля, и они по-разному трактуют
    одни и те же ключи:

    1. Распознавание (`image.py`, `recognition_cache.module_to_dict`) —
       {type, width, depth, height, quantity, facades: {"count": N},
        drawers: {"count": N}, shelves, has_glass, is_corner}, где
       **quantity — число одинаковых корпусов**, а фасады описаны отдельно.
    2. Ручной ввод (`bot/handlers/manual_input.py`) —
       {type, width, depth, height, filling: "doors"|"drawers"|"shelves"|…,
        quantity, has_glass}, где **quantity — число дверей/ящиков/полок**,
       а ключей facades/drawers нет вовсе.

    Третья, ещё более старая схема (деталировка/старые тесты) — размеры с
    суффиксом `_mm` и `facades` списком [{width_mm, height_mm}].

    Приведение здесь: `quantity` ручной схемы разворачивается в
    `facades.count`/`drawers.count`/`shelves`, а сама quantity становится 1
    (один корпус), иначе корпус размножался по числу дверей. Размеры
    принимаются в обоих вариантах записи, фасады-список сводятся к
    `{"count": len(list)}`.
    """
    from app.services.image_analyzer import RecognizedModule

    raw_filling = m.get("filling")
    filling = raw_filling.strip().lower() if isinstance(raw_filling, str) else ""

    has_glass = bool(m.get("has_glass", False))
    quantity = _pick_int(m, ("quantity",), 1)
    quantity = max(1, quantity)

    width = _pick_dim(m, "width", "width_mm")
    depth = _pick_dim(m, "depth", "depth_mm")
    height = _pick_dim(m, "height", "height_mm")

    facades = _normalize_facades(m.get("facades"), has_glass)
    drawers = _normalize_drawers(m.get("drawers"))
    shelves = max(0, _pick_int(m, ("shelves",), 0))

    # Ручная схема: заполнение и количество описаны через `filling`+`quantity`,
    # а не через facades/drawers. Разворачиваем и обнуляем множитель корпусов.
    if filling and facades is None and drawers is None:
        if filling == "doors":
            facades = {"count": quantity, "type": "glass" if has_glass else "doors"}
        elif filling == "drawers":
            drawers = {"count": quantity}
        elif filling == "shelves":
            shelves = quantity
        # lift / wine_rack — механизм/открытая вставка: фасадов-дверей нет
        quantity = 1
    # Если фасады заданы явно (распознавание) — доверяем им, quantity остаётся
    # числом корпусов.

    return RecognizedModule(
        type=m.get("type") or "lower_base",
        width=width,
        depth=depth,
        height=height,
        quantity=quantity,
        has_glass=has_glass,
        facades=facades,
        drawers=drawers,
        shelves=shelves,
        shelf_kind=m.get("shelf_kind"),
        partitions=max(0, _pick_int(m, ("partitions",), 0)),
        is_corner=bool(m.get("is_corner", False)),
        door_system=(str(m["door_system"]).lower() if m.get("door_system") else None),
        handle_mode=(str(m["handle_mode"]).lower() if m.get("handle_mode") else None),
        internal_drawers=max(0, _pick_int(m, ("internal_drawers",), 0)),
        metal_frame=bool(m.get("metal_frame", False)),
        page_id=m.get("page_id"),
        projection_id=m.get("projection_id"),
        physical_object_id=m.get("physical_object_id"),
        element_kind=str(m.get("element_kind") or "carcass"),
        parent_id=m.get("parent_id"),
        confidence=m.get("confidence"),
        template_key=m.get("template_key"),
        construction=m.get("construction"),
        assumptions=list(m.get("assumptions") or []),
        needs_confirmation=bool(m.get("needs_confirmation", False)),
        sales_fronts=m.get("sales_fronts"),
        sales_explicit_shelves=m.get("sales_explicit_shelves") is True,
        sales_filling_proposal=m.get("sales_filling_proposal"),
    )


def _pick_dim(m: dict, *keys) -> int:
    """Размер в мм: принимает и `width`, и `width_mm`; нулевой ключ пропускает.

    Ноль первого ключа не должен «затирать» значение второго: при частичной
    миграции данных встречаются записи вида {"width": 0, "width_mm": 600}.
    """
    for key in keys:
        value = _pick_int(m, (key,), 0)
        if value > 0:
            return value
    return 0


def _pick_int(m: dict, keys, default: int) -> int:
    """Первое непустое целое из набора ключей ("600", "600 мм", 600.0 → 600)."""
    for key in keys:
        if key not in m or m[key] is None:
            continue
        value = m[key]
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
        digits = re.sub(r"[^\d]", "", str(value))
        if digits:
            try:
                return int(digits)
            except ValueError:
                continue
    return default


def _normalize_facades(raw, has_glass: bool = False):
    """Фасады → {"count": N, "type": "doors"|"glass"} (или None).

    Принимает: None; dict {"count"/"quantity", "type"}; список фасадов
    (старый формат [{width_mm, height_mm}] или список индексов и т.п.);
    просто число.
    """
    if raw is None:
        return None

    if isinstance(raw, dict):
        count = _pick_int(raw, ("count", "quantity", "n"), 1)
        if count <= 0:
            return None
        ftype = raw.get("type") or ("glass" if has_glass else "doors")
        return {"count": count, "type": str(ftype)}

    if isinstance(raw, (list, tuple)):
        if not raw:
            return None
        ftype = ""
        for item in raw:
            if isinstance(item, dict) and item.get("type"):
                ftype = str(item["type"])
                break
        if not ftype:
            ftype = "glass" if has_glass else "doors"
        return {"count": len(raw), "type": ftype}

    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        count = int(raw)
        return {"count": count, "type": "doors"} if count > 0 else None

    return None


def _normalize_drawers(raw):
    """Ящики → {"count": N, "type": ...} (или None). Список → len(списка)."""
    if raw is None:
        return None

    if isinstance(raw, dict):
        count = _pick_int(raw, ("count", "quantity", "n"), 1)
        if count <= 0:
            return None
        out = {"count": count}
        if raw.get("type"):
            out["type"] = str(raw["type"])
        return out

    if isinstance(raw, (list, tuple)):
        return {"count": len(raw)} if raw else None

    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        count = int(raw)
        return {"count": count} if count > 0 else None

    return None


def _infer_zone_type(modules: list[dict]) -> str | None:
    """Грубая прикидка типа помещения: верхние базы → кухня (включает авто-GOLA/LED/столешницу)."""
    if any((m.get("type") or "") == "upper_base" for m in modules):
        return "Кухня"
    return None


def _extract_drawer_prices(selected_hardware: dict) -> dict[str, float]:
    """Извлекает цены на ящики."""
    prices = {}
    if "drawers" in selected_hardware:
        drawers = selected_hardware["drawers"]
        if isinstance(drawers, list):
            for drawer in drawers:
                if "price" in drawer and drawer["price"] is not None:
                    key = f"{drawer.get('brand', 'UNKNOWN')} {drawer.get('type', 'standard')} {drawer.get('height_type', 'medium')} {drawer.get('runner_type', '450mm')}"
                    prices[key] = float(drawer["price"])
    return prices


def _derive_glass_items(modules: list[dict]) -> list[dict]:
    """Стеклянные фасады → элементы стекла по геометрии КАЖДОЙ двери (P1-19/P0-03).

    Ручной ввод и распознавание передают только `has_glass`, без размеров.
    Считаем площадь стекла по двери: (ширина/число дверей − 3 мм) ×
    (высота − 4 мм) — те же зазоры, что в quantity_calc. Тип «clear»;
    цена берётся из glass_calc.

    P0-03: элементов столько же, сколько дверей. Раньше на модуль создавался
    ОДИН элемент половинной ширины: две стеклянные двери 800×900 давали
    0,3557 м² вместо 0,7114 (недосчёт 50 %). `module_id`/`door_index`
    позволяют проверить, что одна дверь не оплачена дважды.
    """
    items: list[dict] = []
    for module_index, module in enumerate(modules or []):
        if not module.get("has_glass"):
            continue
        facades = module.get("facades")
        if isinstance(facades, dict):
            count = int(facades.get("count") or 0)
        elif isinstance(facades, list):
            count = len(facades)
        else:
            count = 0
        if count <= 0:
            continue
        width = _pick_dim(module, "width", "width_mm")
        height = _pick_dim(module, "height", "height_mm")
        if width <= 0 or height <= 0:
            continue
        door_width = max(width // count - 3, 0)
        door_height = max(height - 4, 0)
        for door_index in range(count):
            items.append(
                {
                    "type": "clear",
                    "width_mm": door_width,
                    "height_mm": door_height,
                    "tinting": False,
                    "module_id": module_index,
                    "door_index": door_index,
                }
            )
    return items


def _add_glass_to_modules(modules: list[dict], glass_items: list[dict]) -> list[dict]:
    """Привязать элементы стекла к своим модулям (P0-03).

    Раньше всё стекло сваливалось в ПЕРВЫЙ модуль. Для цены это было
    эквивалентно, но проверка «одна дверь — один тип оплаты» становилась
    невозможной: нельзя было сопоставить строку стекла с модулем/дверью.
    Элементы без `module_id` (старые явные `glass_items` из кэша) кладём
    в первый модуль со стеклом — обратная совместимость.
    """
    if not modules or not glass_items:
        return modules

    modules_copy = [module.copy() for module in modules]
    fallback = next(
        (index for index, module in enumerate(modules) if module.get("has_glass")),
        0,
    )
    by_module: dict[int, list[dict]] = {}
    for item in glass_items:
        module_id = item.get("module_id")
        if not isinstance(module_id, int) or not 0 <= module_id < len(modules_copy):
            module_id = fallback
        by_module.setdefault(module_id, []).append(item)

    for module_id, items in by_module.items():
        modules_copy[module_id]["glass_items"] = items
    return modules_copy


def _generate_details_for_modules(modules: list[dict]) -> list[dict]:
    """Генерирует детали для модулей."""
    modules_with_details = []

    for module in modules:
        module_copy = module.copy()
        details = []

        width = module.get("width", 0)
        depth = module.get("depth", 0)
        height = module.get("height", 0)
        filling = module.get("filling", "doors")
        quantity = module.get("quantity", 1)

        material = "ldsp"  # по умолчанию

        # Корпусные детали (всегда)
        if width > 0 and height > 0:
            # Задняя стенка
            details.append({
                "name": "Задняя стенка",
                "material": material,
                "width_mm": width,
                "height_mm": height
            })

        if depth > 0 and height > 0:
            # Боковины
            details.append({
                "name": "Левая боковина",
                "material": material,
                "width_mm": depth,
                "height_mm": height
            })
            details.append({
                "name": "Правая боковина",
                "material": material,
                "width_mm": depth,
                "height_mm": height
            })

        if width > 0 and depth > 0:
            # Дно
            details.append({
                "name": "Дно",
                "material": material,
                "width_mm": width,
                "height_mm": depth
            })

        # Наполнение
        if filling == "shelves" and quantity > 0 and width > 0 and depth > 0:
            # Полки
            for i in range(quantity):
                details.append({
                    "name": f"Полка {i+1}",
                    "material": material,
                    "width_mm": width,
                    "height_mm": depth
                })
        elif filling == "drawers":
            # Ящики - добавляем в module["drawers"]
            module_copy["drawers"] = []
            for i in range(quantity):
                module_copy["drawers"].append({
                    "type": "standard",
                    "brand": "BOYARD",  # по умолчанию
                    "height_type": "medium"
                })

        # Фасады
        if filling in ["doors", "drawers"]:
            # Добавляем фасады
            module_copy["facades"] = []
            facade_count = quantity if filling == "doors" else 1  # для ящиков обычно 1 фасад на модуль
            for i in range(facade_count):
                module_copy["facades"].append({
                    "width_mm": width,
                    "height_mm": height,
                    "type": "mdf" if not module.get("has_glass", False) else "glass"
                })

        module_copy["details"] = details
        modules_with_details.append(module_copy)

    return modules_with_details


def _get_average_sheet_price(material_prices: dict[str, float]) -> float:
    """Средняя цена листа."""
    if not material_prices:
        return 0
    prices = [p for p in material_prices.values() if p is not None]
    if not prices:
        return 0
    return sum(prices) / len(prices)
