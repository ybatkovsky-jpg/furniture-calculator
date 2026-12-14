"""Варианты коммерческого предложения: стандарт / премиум / VIP.

Один и тот же состав считается трижды — меняются материалы и фурнитура.
Ступени заданы **по назначению и атрибутам позиции**, а не по цене: в прайсе
есть стеновые панели и подъёмники, и «самая дорогая ЛДСП» оказывается панелью
600×4200×8.

Что изменилось (пакет 2026-12-14)
---------------------------------
1. Прайс читается одним загрузчиком `variant_catalog.load_catalog` через
   `price_source` — тот же путь к БД, что у сметы, и только на чтение.
2. Выбор материала идёт по правилу ступени и проверкам совместимости
   (единица, толщина, формат, декор, назначение). Цена не задаёт порядок
   кандидатов; при неоднозначности решают атрибуты и ID, а не прайс-лист.
3. В снимке варианта хранятся артикулы: SKU, внутренний код и ID позиции
   прайса, статус подтверждения цены.
4. Толщина фасада меняет геометрию (`app.domain.facade_geometry`): общая
   глубина, ширина створки, пометки для технолога.

Расчёт каждого варианта по-прежнему идёт через `calculate_full_cost` —
второго калькулятора нет.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.domain.facade_geometry import (
    FACADE_BASE_THICKNESS_MM,
    apply_facade_thickness,
)
from app.services.calc_engine import calculate_full_cost
from app.services.cost_calc import DiscountInfo
from app.services.price_book import load_price_book_sync
from app.services.price_source import DEFAULT_DB_PATH, resolve_db_path
from app.services.variant_catalog import (
    ROLE_CATEGORIES,
    Requirements,
    Rule,
    Selection,
    load_catalog,
    select_entry,
)

# Совместимость: исторический путь к прайсу. Тесты и веб подменяют DB_PATH.
DB_PATH = DEFAULT_DB_PATH

CATEGORIES = ROLE_CATEGORIES

# Ступени: (название, описание, правила по ролям комплектации).
# `require` — обязательные подстроки, `prefer` — приоритет внутри правила,
# `forbid` — что не может попасть в ступень (Push, внутренние ящики, и т. п.).
TIERS: tuple[tuple[str, str, dict[str, Rule]], ...] = (
    (
        "Стандарт",
        "Практичное решение: надёжные материалы без переплаты",
        {
            "ldsp": Rule(require=("томлесдрев",)),
            "facades": Rule(
                require=("пвх",),
                prefer=("простая фрезеровка", "(i группа)", "i категория"),
                forbid=("сложная", "премиум", "18/19"),
            ),
            "hinges": Rule(
                require=("петля",),
                prefer=("петля evo накладная", "боярд evo 90"),
                forbid=("155", "ф/п", "узкой алюм", "холодильник"),
            ),
            "drawers": Rule(
                require=("старт",),
                prefer=("h=86", "низких фасадов"),
                forbid=("push",),
            ),
            "handles": Rule(require=("ручк",), prefer=("торцевая",)),
            "edge": Rule(
                require=("extravert",),
                prefer=("0,4*19", "0.4*19", "0,4*35", "0.4*35"),
            ),
        },
    ),
    (
        "Премиум",
        "Оптимальный выбор: износостойкие фасады и доводчики",
        {
            "ldsp": Rule(require=("lamarty",), prefer=("однотон",)),
            "facades": Rule(
                require=("акрилов",),
                prefer=("матовый",),
                forbid=("металлик",),
            ),
            "hinges": Rule(
                require=("петля",),
                prefer=(
                    "боярд evo 155",
                    "hettich накладная",
                    "blum накладная",
                    "боярд evo 90",
                ),
                forbid=("узкой алюм", "холодильник"),
            ),
            "drawers": Rule(
                require=("ящик",),
                prefer=("avantech you", "innotech"),
                forbid=("внутренний", "p20", "духовк"),
            ),
            "handles": Rule(require=("ручк",), prefer=("торцевая",)),
            "edge": Rule(require=("egger",), prefer=("0,4*19", "0.4*19")),
        },
    ),
    (
        "VIP",
        "Премиум: акрил или эмаль, фурнитура Blum / LEGRABOX",
        {
            "ldsp": Rule(
                require=("egger",),
                forbid=("стеновая", "панель", "столешниц"),
            ),
            "facades": Rule(
                require=("акрилов",),
                prefer=("глянец металлик",),
                forbid=("матовый",),
            ),
            "hinges": Rule(
                require=("петля",),
                prefer=("blum 155", "blum накладная", "hettich накладная"),
                forbid=("холодильник", "узкой алюм"),
            ),
            "drawers": Rule(
                require=("legrabox",),
                forbid=("внутренний", "tip on", "духовк", "push"),
            ),
            "handles": Rule(require=("ручк",), prefer=("торцевая",)),
            "edge": Rule(
                prefer=("supramat", "agt 1*22", "agt"),
                forbid=("eter",),
            ),
        },
    ),
)

VARIANT_IDS = ("base", "standard", "comfort")
# Соответствие уровня предложения и внутреннего id варианта.
VARIANT_TIERS = {"base": "standard", "standard": "premium", "comfort": "vip"}


@dataclass
class Variant:
    """Один вариант КП."""

    name: str
    description: str
    materials_text: str
    final_cash: float
    final_noncash: float
    cost_price: float
    modules: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    id: str = ""
    # Канонический уровень предложения: standard | premium | vip.
    # Русские названия («Стандарт», «Премиум», «VIP») — подписи для КП,
    # а tier — стабильный идентификатор для аудита и сравнения версий.
    tier: str = ""
    can_issue_kp: bool = True
    missing_prices: list[str] = field(default_factory=list)
    # Пакет 2026-12-14: артикулы, проверка совместимости, геометрия фасада.
    articles: list[dict] = field(default_factory=list)
    selection: dict[str, dict] = field(default_factory=dict)
    geometry: list[dict] = field(default_factory=list)
    facade_thickness_mm: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Сериализация для снимка утверждённого КП."""
        return {
            "id": self.id,
            "tier": self.tier,
            "name": self.name,
            "description": self.description,
            "materials_text": self.materials_text,
            "final_cash": self.final_cash,
            "final_noncash": self.final_noncash,
            "cost_price": self.cost_price,
            "warnings": list(self.warnings),
            "can_issue_kp": self.can_issue_kp,
            "missing_prices": list(self.missing_prices),
            "articles": list(self.articles),
            "selection": dict(self.selection),
            "geometry": list(self.geometry),
            "facade_thickness_mm": self.facade_thickness_mm,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Variant:
        return cls(
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""),
            materials_text=str(data.get("materials_text") or ""),
            final_cash=float(data.get("final_cash") or 0),
            final_noncash=float(data.get("final_noncash") or 0),
            cost_price=float(data.get("cost_price") or 0),
            warnings=list(data.get("warnings") or []),
            id=str(data.get("id") or ""),
            tier=str(data.get("tier") or ""),
            can_issue_kp=bool(data.get("can_issue_kp", True)),
            missing_prices=list(data.get("missing_prices") or []),
            articles=list(data.get("articles") or []),
            selection=dict(data.get("selection") or {}),
            geometry=list(data.get("geometry") or []),
            facade_thickness_mm=data.get("facade_thickness_mm"),
        )


def _catalog(db_path: str | Path | None = None) -> dict[str, list[dict]]:
    """Активные позиции прайса по ролям через единый загрузчик."""
    return load_catalog(db_path if db_path is not None else DB_PATH)


def _materials_for(
    catalog: dict[str, list[dict]],
    rules: dict[str, Rule],
    requirements: Requirements,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    str,
    list[dict],
    dict[str, Selection],
    list[str],
]:
    """Подобрать комплектацию варианта и собрать проверяемый снимок."""
    selections: dict[str, Selection] = {}
    for role in ROLE_CATEGORIES:
        rule = rules.get(role, Rule())
        selections[role] = select_entry(catalog.get(role, []), role, rule, requirements)

    def article(role: str) -> dict | None:
        selection = selections[role]
        return selection.article(role) if selection.entry is not None else None

    materials: dict[str, Any] = {}
    ldsp = selections["ldsp"].entry
    if ldsp is not None:
        materials["ldsp"] = {
            "id": ldsp.id,
            "name": ldsp.name,
            "price": ldsp.price,
            "price_unit": ldsp.unit,
            "thickness_mm": ldsp.thickness_mm,
            "brand": ldsp.brand,
            "sku": ldsp.sku or None,
            "internal_id": ldsp.internal_id or None,
            "sheet_format_mm": list(ldsp.sheet_format_mm) if ldsp.sheet_format_mm else None,
        }
    edge = selections["edge"].entry
    if edge is not None:
        materials["edge"] = {
            "id": edge.id,
            "name": edge.name,
            "price": edge.price,
            "sku": edge.sku or None,
            "internal_id": edge.internal_id or None,
            "thickness_mm": edge.edge_size_mm[0],
            "width_mm": edge.edge_size_mm[1],
        }
    facade = selections["facades"].entry
    if facade is not None:
        materials["facades"] = {
            "id": facade.id,
            "name": facade.name,
            "price": facade.price,
            "price_unit": facade.unit,
            "thickness_mm": facade.thickness_mm,
            "decor": facade.decor,
            "sku": facade.sku or None,
            "internal_id": facade.internal_id or None,
        }

    hardware: dict[str, Any] = {}
    for role, key in (("hinges", "hinges"), ("drawers", "drawers"), ("handles", "handles")):
        entry = selections[role].entry
        if entry is not None:
            hardware[key] = {
                "id": entry.id,
                "name": entry.name,
                "price": entry.price,
                "brand": entry.brand or None,
                "sku": entry.sku or None,
                "internal_id": entry.internal_id or None,
            }

    parts = [
        f"Корпус: {ldsp.name}" if ldsp else "",
        f"Фасады: {facade.name}" if facade else "",
        f"Кромка: {edge.name}" if edge else "",
        f"Петли: {hardware['hinges']['name']}" if "hinges" in hardware else "",
        f"Ящики: {hardware['drawers']['name']}" if "drawers" in hardware else "",
    ]
    articles = [item for item in (article(role) for role in ROLE_CATEGORIES) if item]
    warnings: list[str] = []
    for role, selection in selections.items():
        for warning in selection.warnings:
            warnings.append(f"{role}: {warning}")
        if selection.entry is None:
            reason = (
                "нет совместимой позиции"
                if selection.compatibility == "mismatch"
                else "подходящая позиция не найдена"
            )
            warnings.append(f"{role}: {reason}")
    return (
        materials,
        hardware,
        "; ".join(part for part in parts if part),
        articles,
        selections,
        warnings,
    )


def _selection_snapshot(selections: dict[str, Selection]) -> dict[str, dict]:
    snapshot: dict[str, dict] = {}
    for role, selection in selections.items():
        entry = selection.entry
        snapshot[role] = {
            "compatibility": selection.compatibility,
            "matched_by": selection.matched_by,
            "price_item_id": entry.id if entry else None,
            "article": entry.article if entry else None,
            "article_status": entry.article_status if entry else None,
            "name": entry.name if entry else None,
            "unit": entry.unit if entry else None,
            "unit_price": entry.price if entry else None,
            "thickness_mm": entry.thickness_mm if entry else None,
            "sheet_format_mm": list(entry.sheet_format_mm)
            if entry and entry.sheet_format_mm
            else None,
            "decor": entry.decor if entry else None,
            "confirmation_status": entry.confirmation_status if entry else None,
            "warnings": list(selection.warnings),
            "rejected_count": len(selection.rejected),
        }
    return snapshot


def _hinge_facade_note(facade_thickness: float | None, selections: dict[str, Selection]) -> list[str]:
    """Проверка пары «толщина фасада ↔ петли» без выдуманных норм."""
    if facade_thickness is None or selections["hinges"].entry is None:
        return []
    if abs(facade_thickness - FACADE_BASE_THICKNESS_MM) > 2:
        return [
            (
                "петли: толщина фасада "
                f"{facade_thickness:g} мм отличается от базовой "
                f"{FACADE_BASE_THICKNESS_MM:g} мм — проверить накладку/ответную планку"
            )
        ]
    return []


def build_variants(
    modules: list[dict],
    *,
    zone_type: str | None = None,
    options: dict | None = None,
    discount_percent: float = 0.0,
    catalog: dict[str, list[dict]] | None = None,
    price_book: dict[str, float] | None = None,
    policy: Any | None = None,
    db_path: str | Path | None = None,
    corpus_thickness_mm: float = 16.0,
    facade_mounting: str = "overlay",
) -> list[Variant]:
    """Посчитать варианты КП по одному и тому же составу.

    `catalog` можно передать готовым — тестам не нужна рабочая БД.
    """
    if catalog is None:
        catalog = _catalog(db_path)
    if price_book is None:
        try:
            # ХДФ, крепёж, цоколь, LED, подъёмники, ручки, столешница: без этого
            # набора эти строки уходили в ноль и занижали смету.
            price_book = load_price_book_sync(
                resolve_db_path(db_path) if db_path is not None else DB_PATH
            )
        except Exception:  # noqa: BLE001 — без прайса считаем как раньше
            price_book = {}
    variants: list[Variant] = []

    for index, (name, description, rules) in enumerate(TIERS):
        requirements = Requirements(corpus_thickness_mm=corpus_thickness_mm)
        materials, hardware, materials_text, articles, selections, selection_warnings = (
            _materials_for(catalog, rules, requirements)
        )
        if not materials.get("ldsp"):
            continue
        facade_thickness = (
            selections["facades"].entry.thickness_mm
            if selections["facades"].entry is not None
            else None
        )
        variant_modules, geometry = apply_facade_thickness(
            modules,
            facade_thickness,
            mounting=facade_mounting,
        )
        discount = (
            DiscountInfo(discount_type="percent", discount_value=discount_percent)
            if discount_percent > 0
            else None
        )
        result = calculate_full_cost(
            variant_modules,
            materials,
            hardware,
            [],
            discount_info=discount,
            zone_type=zone_type,
            options=options or None,
            price_book=price_book,
            settings=policy,
        )
        breakdown = result.cost_breakdown
        cash = float(breakdown.final_cash)
        noncash = float(breakdown.final_noncash)
        warnings = list(dict.fromkeys(
            list(result.warnings or [])
            + list(selection_warnings)
            + _hinge_facade_note(facade_thickness, selections)
        ))
        can_issue = bool(result.can_issue_kp) and all(
            selection.compatibility != "mismatch" for selection in selections.values()
        )
        variants.append(
            Variant(
                name=name,
                description=description,
                materials_text=materials_text,
                final_cash=cash,
                final_noncash=noncash,
                cost_price=float(breakdown.cost_price),
                modules=variant_modules,
                warnings=warnings,
                id=VARIANT_IDS[index],
                tier=VARIANT_TIERS[VARIANT_IDS[index]],
                can_issue_kp=can_issue,
                missing_prices=list(result.missing_prices or []),
                articles=articles,
                selection=_selection_snapshot(selections),
                geometry=geometry,
                facade_thickness_mm=facade_thickness,
            )
        )
    return variants
