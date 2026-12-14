"""REAL-KITCHEN-02: восстановленная компоновка реальной кухни.

Источники (вне репозитория, обезличенная папка проекта):

* полная визуализация из КП 29.06 (702×442, извлечена из PDF);
* подтверждённая менеджером структура U1/U2/L1/L2/L3;
* PRO100 `details.txt`/`elements.txt` (габариты деталей и фурнитуры).

Компоновка — **реконструкция**, а не сертифицированная модель PRO100:
пространственных координат модулей в выгрузке нет. Подтверждённые
менеджером размеры сохранены, недостающие правые секции добавлены по
полной визуализации, а спорная ширина L3 (800 в подтверждении против
526-мм короба Tandem в PRO100) пересмотрена по фактической деталировке.
Все такие решения записаны в `RECONSTRUCTION_ASSUMPTIONS`.

Этот модуль только строит дерево/спецификацию/геометрию для существующего
ядра сметы. Нового расчётного ядра здесь нет.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from app.services.bazis_spec import BazisSpec
from app.services.bazis_tree_import import tree_to_spec

PROJECT_NAME = "REAL-KITCHEN-02"

BODY_MATERIAL = "ЛДСП LAMARTY 16 мм (белый)"
FACADE_MATERIAL = "Фасад МДФ EVOGLOSS P101 Bianco 19 мм"
HDF_MATERIAL = "ХДФ 3 мм"
GLASS_MATERIAL = "Стекло 5 мм"
ALUMINUM_FRAME_MATERIAL = "Алюминиевый профиль витрины"
EDGE_LDSP = "Кромка LAMARTY 0,4*19"
EDGE_FACADE = "Кромка EVO 1*22"


@dataclass(frozen=True)
class RealModule:
    key: str
    name: str
    kind: str
    x_mm: float
    width_mm: float
    height_mm: float
    depth_mm: float
    y_mm: float = 0.0
    doors: int = 0
    door_kind: str = "hinged"
    shelves: int = 0
    shelf_kind: str = "ldsp"
    drawers: int = 0
    evidence: str = ""


# Подтверждены менеджером: U1, U2, L1, L2, L3 (ширина/высота/глубина).
# T1, U3, L4 добавлены по полной визуализации; L3 — по деталям Tandem.
RECONSTRUCTION_ASSUMPTIONS = (
    (
        "T1: 700×2470×600 — высокий блок холодильника; высота/глубина из "
        "PRO100 (боковины 600×2470), ширина 700 по визуализации и общему "
        "ряду 3800."
    ),
    (
        "U3: 1100×720×350 — правая верхняя секция, которой нет в "
        "подтверждённых 5 модулях; взята по полной визуализации и остатку "
        "ряда 3800."
    ),
    (
        "L4: 1000×820×560 — база под мойку справа; в подтверждённых 5 "
        "модулях отсутствует; 1000 согласуется с деталью столешницы 990 и "
        "полной визуализацией."
    ),
    (
        "L3: принята 600 мм, а не 800 из предварительного подтверждения: "
        "четыре короба Tandem имеют ширину 526 мм (526+2×16 ≈ 558, "
        "внутренняя ширина базы 568 мм), что соответствует модулю 600 мм."
    ),
    (
        "Высота низа 820 мм, верх начинается с 1500 мм (подтверждено); "
        "столешница, техника и фартук — декоративный контекст, не входят в "
        "смету."
    ),
    (
        "Фасад 19 мм по PRO100; в текущем прайсе EVOGLOSS есть только 16/18 "
        "мм — цена 18-мм листа к 19-мм фасаду не применяется."
    ),
)


MODULES: tuple[RealModule, ...] = (
    RealModule(
        "T1", "Высокий блок холодильника", "tall_fridge",
        x_mm=0, width_mm=700, height_mm=2470, depth_mm=600,
        doors=1, door_kind="lift", shelves=1,
        evidence="PRO100: стойка 600×2470; визуализация; общий ряд 3800",
    ),
    RealModule(
        "U1", "Верхняя витрина левая", "upper_glass",
        x_mm=700, width_mm=700, height_mm=720, depth_mm=350, y_mm=1500,
        doors=1, shelves=3, shelf_kind="glass",
        evidence="подтверждено менеджером: 700×720×350",
    ),
    RealModule(
        "U2", "Верхняя витрина правая", "upper_glass",
        x_mm=1800, width_mm=900, height_mm=720, depth_mm=350, y_mm=1500,
        doors=1, shelves=3, shelf_kind="glass",
        evidence="подтверждено менеджером: 900×720×350",
    ),
    RealModule(
        "U3", "Верхний шкаф правый", "upper",
        x_mm=2700, width_mm=1100, height_mm=720, depth_mm=350, y_mm=1500,
        doors=3, shelves=2,
        evidence="полная визуализация; остаток ряда 3800",
    ),
    RealModule(
        "L1", "Нижняя база левая", "lower",
        x_mm=700, width_mm=700, height_mm=820, depth_mm=560,
        doors=2, shelves=1,
        evidence="подтверждено менеджером: 700×820×560",
    ),
    RealModule(
        "L2", "Нижняя база с духовкой", "lower_oven",
        x_mm=1400, width_mm=800, height_mm=820, depth_mm=560,
        doors=0, shelves=0,
        evidence="подтверждено менеджером: 800×820×560; техника — контекст",
    ),
    RealModule(
        "L3", "Нижняя база с ящиками", "lower_drawers",
        x_mm=2200, width_mm=600, height_mm=820, depth_mm=560,
        drawers=4, shelves=0,
        evidence="4 короба Tandem 526 мм + визуализация; уточнение к 800",
    ),
    RealModule(
        "L4", "Нижняя база под мойку", "lower_sink",
        x_mm=2800, width_mm=1000, height_mm=820, depth_mm=560,
        doors=2, shelves=1,
        evidence="полная визуализация; столешница 990 из PRO100",
    ),
)


SOURCE_HARDWARE: tuple[dict[str, Any], ...] = (
    {"name": "Петля FIRMAX накладная с доводчиком", "quantity": 15,
     "unit": "шт", "source": "elements.txt"},
    {"name": "Петля FIRMAX накладная d=35 с доводчиком", "quantity": 12,
     "unit": "шт", "source": "elements.txt"},
    {"name": "Дверная ручка правая", "quantity": 2, "unit": "шт",
     "source": "elements.txt"},
    {"name": "Клипса на цоколь для опоры мебельной пластиковой", "quantity": 12,
     "unit": "шт", "source": "elements.txt"},
    {"name": "ножка кухонная", "quantity": 24, "unit": "шт",
     "source": "elements.txt"},
    {"name": "Подвеска CAMAR на саморезах универсальная 804.16.01.VI.00 белый",
     "quantity": 12, "unit": "шт", "source": "elements.txt"},
    {"name": "Подъемный механизм AVENTOS HK-XS: силовой механизм",
     "quantity": 1, "unit": "шт", "source": "elements.txt"},
    {"name": "Подъемный механизм AVENTOS HK-XS: крепление фасада",
     "quantity": 1, "unit": "шт", "source": "elements.txt"},
    {"name": "Подъемный механизм AVENTOS HK-XS: крепление корпуса",
     "quantity": 1, "unit": "шт", "source": "elements.txt"},
    {"name": "Розетка 2 (тройная)", "quantity": 3, "unit": "шт",
     "source": "elements.txt"},
    {"name": "Саморез 3,5×15", "quantity": 24, "unit": "шт",
     "source": "elements.txt"},
    {"name": "Саморез 4×16", "quantity": 64, "unit": "шт",
     "source": "elements.txt"},
    {"name": "GOLA профиль 80.G12.AL707 (3 м)", "quantity": 3, "unit": "шт",
     "source": "elements.txt"},
    {"name": "Ящик FIRMAX с тонкой металлической боковиной", "quantity": 4,
     "unit": "шт", "source": "offer 29.06"},
)


def _edge_meta(material_name: str) -> tuple[str, dict | None]:
    if "LAMARTY" in material_name and material_name.startswith("ЛДСП"):
        return EDGE_LDSP, {
            "article": None, "name": "LAMARTY 0,4*19", "item_id": None,
            "width_mm": 19.0, "thickness_mm": 0.4, "status": "unresolved",
            "note": "цена LAMARTY 0,4*19 отсутствует в текущем прайсе",
        }
    if material_name.startswith("Фасад"):
        return EDGE_FACADE, {
            "article": "CAT-00034", "name": "EVO 1*22", "item_id": 34,
            "width_mm": 22.0, "thickness_mm": 1.0, "status": "tier_article",
            "note": "кромка МДФ по прайсу проекта",
        }
    return "", None


def _variant_material(material_name: str, thickness: float) -> dict | None:
    if material_name == BODY_MATERIAL:
        return {
            "name": "LAMARTY однотон (белый, 16 мм)",
            # Артикул не подтверждён исходным PRO100/КП для конкретной
            # позиции: реконструкция не вправе назначать ценовую позицию.
            "article": None,
            "item_id": None,
            "thickness_mm": thickness,
            "thickness_status": "project_evidence",
            "decor_code": "LAMARTY white",
        }
    if material_name == FACADE_MATERIAL:
        return {
            "name": "EVOGLOSS P101 Bianco",
            "article": None,
            "item_id": None,
            "thickness_mm": thickness,
            "thickness_status": "pro100_19mm",
            "decor_code": "P101 Bianco",
        }
    if material_name == HDF_MATERIAL:
        return {"name": "ХДФ 3 мм", "article": None, "item_id": None,
                "thickness_mm": thickness, "thickness_status": "pro100"}
    if material_name == GLASS_MATERIAL:
        return {"name": "Стекло 5 мм", "article": None, "item_id": None,
                "thickness_mm": thickness, "thickness_status": "visualization"}
    if material_name == ALUMINUM_FRAME_MATERIAL:
        return {
            "name": "Алюминиевый профиль витрины",
            "article": None, "item_id": None, "thickness_mm": thickness,
            "thickness_status": "source_offer",
            "decor_code": "aluminum",
        }
    return None


def _panel(
    tree: dict,
    module: RealModule,
    slug: str,
    name: str,
    material: str,
    dimensions: tuple[float, float, float],
    origin: tuple[float, float, float],
    axes: tuple[tuple[float, float, float], ...],
) -> None:
    """Добавить прямоугольную панель с реальной ориентацией и мировыми границами."""
    width, height, thickness = dimensions
    x_axis, y_axis, z_axis = axes
    corners = [
        [
            origin[i] + x_axis[i] * sx + y_axis[i] * sy + z_axis[i] * sz
            for i in range(3)
        ]
        for sx in (0.0, width)
        for sy in (0.0, height)
        for sz in (0.0, thickness)
    ]
    low = [round(min(point[i] for point in corners), 4) for i in range(3)]
    high = [round(max(point[i] for point in corners), 4) for i in range(3)]
    edge_name, edge_variant = _edge_meta(material)
    butts = []
    if edge_variant is not None and edge_name:
        for side in range(4):
            butts.append({
                "sign": "Кромка",
                "material": edge_name,
                "width": edge_variant["width_mm"],
                "thickness": edge_variant["thickness_mm"],
                "elem": side,
                "variant_edge": copy.deepcopy(edge_variant),
            })
    tree["objects"].append({
        "path": f"real.{module.key}.{slug}",
        "name": name,
        "material": material,
        "w": width,
        "h": height,
        "thickness": thickness,
        "contour": [
            {"len": width}, {"len": height}, {"len": width}, {"len": height},
        ],
        "butts": butts,
        "transform": {
            "origin": list(origin),
            "x": list(x_axis),
            "y": list(y_axis),
            "z": list(z_axis),
        },
        "bounds_mm": {"min": low, "max": high},
        "variant_material": _variant_material(material, thickness),
        "real_module": module.key,
    })


def _cabinet_box(tree: dict, module: RealModule, *, shelves: int = 0,
                 shelf_kind: str = "ldsp") -> None:
    """Боковины, дно/крыша, стенка и полки одной секции."""
    x0, y0, z0 = module.x_mm, module.y_mm, 0.0
    width, height, depth = module.width_mm, module.height_mm, module.depth_mm
    side_axes = ((0, 0, 1), (0, 1, 0), (1, 0, 0))
    # Левая/правая боковина: локальная X — глубина, Y — высота, Z — толщина.
    _panel(tree, module, "side_l", "Бок левый", BODY_MATERIAL,
           (depth, height, 16), (x0, y0, z0), side_axes)
    _panel(tree, module, "side_r", "Бок правый", BODY_MATERIAL,
           (depth, height, 16), (x0 + width - 16, y0, z0), side_axes)
    # Горизонтальные: X — ширина, Y — глубина, Z — толщина (вверх).
    horizontal_axes = ((1, 0, 0), (0, 0, 1), (0, 1, 0))
    _panel(tree, module, "bottom", "Дно", BODY_MATERIAL,
           (width - 32, depth, 16), (x0 + 16, y0, z0), horizontal_axes)
    _panel(tree, module, "top", "Крыша", BODY_MATERIAL,
           (width - 32, depth, 16),
           (x0 + 16, y0 + height - 16, z0), horizontal_axes)
    _panel(tree, module, "back", "Задняя стенка", HDF_MATERIAL,
           (width - 20, height - 20, 3), (x0 + 10, y0 + 10, 0),
           ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    for index in range(shelves):
        y = y0 + 140 + index * max(120, (height - 300) / max(shelves, 1))
        if y > y0 + height - 60:
            continue
        shelf_material = GLASS_MATERIAL if shelf_kind == "glass" else BODY_MATERIAL
        shelf_thickness = 5 if shelf_kind == "glass" else 16
        _panel(tree, module, f"shelf_{index + 1}", "Полка", shelf_material,
               (width - 32, depth - 30, shelf_thickness),
               (x0 + 16, y, z0 + 15), horizontal_axes)


def _fronts(tree: dict, module: RealModule, material: str,
            *, y_offset: float = 100.0) -> None:
    """Фасады/дверцы с зазором 3 мм; для витрин — стекло в алюм. рамке."""
    x0, width = module.x_mm, module.width_mm
    y = module.y_mm + (y_offset if module.kind.startswith("lower") else 0.0)
    height = module.height_mm - (y_offset if module.kind.startswith("lower") else 0.0)
    if module.drawers:
        gap = 3.0
        part_height = (height - gap * (module.drawers + 1)) / module.drawers
        for index in range(module.drawers):
            panel_y = y + gap + index * (part_height + gap)
            _panel(tree, module, f"drawer_front_{index + 1}",
                   "Фасад ящика", material,
                   (width - 6, part_height, 19),
                   (x0 + 3, panel_y, module.depth_mm),
                   ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        return
    doors = module.doors
    if doors <= 0:
        return
    gap = 3.0
    door_width = (width - gap * (doors + 1)) / doors
    door_height = height - gap * 2
    door_material = GLASS_MATERIAL if module.kind == "upper_glass" else material
    thickness = 5 if module.kind == "upper_glass" else 19
    for index in range(doors):
        if module.door_kind == "lift":
            panel_height = 567.0
            panel_y = module.y_mm + module.height_mm - 3 - panel_height
            panel_width = width - 6
            panel_x = x0 + 3
        else:
            panel_height = door_height
            panel_y = y + gap
            panel_width = door_width
            panel_x = x0 + gap + index * (door_width + gap)
        _panel(tree, module, f"door_{index + 1}", "Дверь", door_material,
               (panel_width, panel_height, thickness),
               (panel_x, panel_y, module.depth_mm),
               ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        if module.kind == "upper_glass":
            # Тонкая алюминиевая рамка витрины из КП 29.06.
            frame = 20.0
            frame_z = module.depth_mm + thickness
            for suffix, dims, origin in (
                ("frame_l", (frame, panel_height, 18),
                 (panel_x, panel_y, frame_z)),
                ("frame_r", (frame, panel_height, 18),
                 (panel_x + panel_width - frame, panel_y, frame_z)),
                ("frame_t", (panel_width - 2 * frame, frame, 18),
                 (panel_x + frame, panel_y + panel_height - frame, frame_z)),
                ("frame_b", (panel_width - 2 * frame, frame, 18),
                 (panel_x + frame, panel_y, frame_z)),
            ):
                _panel(
                    tree, module, f"{suffix}_{index + 1}",
                    "Алюминиевая рамка", ALUMINUM_FRAME_MATERIAL,
                    dims, origin, ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
                )


def _drawer_boxes(tree: dict, module: RealModule) -> None:
    """Четыре короба Tandem по деталям PRO100 (526/494/217 мм)."""
    if not module.drawers:
        return
    x0 = module.x_mm + (module.width_mm - 526) / 2
    y0 = module.y_mm + 130
    for index in range(module.drawers):
        base_y = y0 + index * 155
        # Боковины короба: локальная X — глубина 526, Y — высота 230.
        for side, x in (("l", x0), ("r", x0 + 494)):
            _panel(tree, module, f"box_{index + 1}_{side}", "Боковина ящика",
                   BODY_MATERIAL, (526, 230, 16), (x, base_y, 30),
                   ((0, 0, 1), (0, 1, 0), (1, 0, 0)))
        _panel(tree, module, f"box_{index + 1}_bottom", "Дно ящика",
               BODY_MATERIAL, (494, 526, 16), (x0 + 16, base_y, 30),
               ((1, 0, 0), (0, 0, 1), (0, 1, 0)))
        _panel(tree, module, f"box_{index + 1}_back", "Зад ящика",
               BODY_MATERIAL, (526, 217, 16), (x0, base_y + 13, 30),
               ((1, 0, 0), (0, 1, 0), (0, 0, 1)))


def build_real_kitchen_tree() -> dict:
    """Собрать дерево мебели REAL-KITCHEN-02 (без техники и фартука)."""
    tree: dict[str, Any] = {
        "job_id": "real-kitchen-02",
        "source": "reconstruction_from_PDF_PRO100_confirmed_structure",
        "objects": [],
        "decorative_context": [],
    }
    for module in MODULES:
        if module.kind == "tall_fridge":
            _cabinet_box(tree, module, shelves=module.shelves)
            # Верхний отсек над холодильником и подъёмный фасад.
            horizontal = ((1, 0, 0), (0, 0, 1), (0, 1, 0))
            _panel(tree, module, "fridge_top", "Крыша над холодильником",
                   BODY_MATERIAL, (module.width_mm - 32, module.depth_mm, 16),
                   (module.x_mm + 16, 1882, 0), horizontal)
            _fronts(tree, module, FACADE_MATERIAL)
        else:
            _cabinet_box(
                tree, module, shelves=module.shelves,
                shelf_kind=module.shelf_kind,
            )
            _fronts(tree, module, FACADE_MATERIAL)
            _drawer_boxes(tree, module)
    # Две правые ручки на базу мойки (элемент исходной фурнитуры).
    for index, door_index in enumerate((1, 2)):
        x = MODULES[-1].x_mm + (0 if door_index == 1 else MODULES[-1].width_mm / 2) + 30
        tree["objects"].append({
            "path": f"real.L4.handle_{index + 1}",
            "name": "Дверная ручка правая",
            "material": "metal",
            "count": None,
            "thickness": 0,
            "bounds_mm": {
                "min": [x, 100 + 300, MODULES[-1].depth_mm + 20],
                "max": [x + 20, 100 + 420, MODULES[-1].depth_mm + 40],
            },
            "variant_hardware": {
                "kind": "handles", "article": None,
                "name": "Дверная ручка правая", "item_id": None,
            },
        })
    return tree


def _context_panel(
    tree: dict,
    path: str,
    name: str,
    material: str,
    dimensions: tuple[float, float, float],
    origin: tuple[float, float, float],
    axes: tuple[tuple[float, float, float], ...],
    *,
    render_name: str,
    decor_code: str | None = None,
    note: str = "декоративный контекст исходной визуализации; в смету не входит",
) -> None:
    width, height, thickness = dimensions
    x_axis, y_axis, z_axis = axes
    corners = [
        [
            origin[i] + x_axis[i] * sx + y_axis[i] * sy + z_axis[i] * sz
            for i in range(3)
        ]
        for sx in (0.0, width)
        for sy in (0.0, height)
        for sz in (0.0, thickness)
    ]
    tree["objects"].append({
        "path": path,
        "name": name,
        "material": material,
        "w": width,
        "h": height,
        "thickness": thickness,
        "contour": [
            {"len": width}, {"len": height}, {"len": width}, {"len": height},
        ],
        "butts": [],
        "transform": {
            "origin": list(origin),
            "x": list(x_axis),
            "y": list(y_axis),
            "z": list(z_axis),
        },
        "bounds_mm": {
            "min": [round(min(point[i] for point in corners), 4) for i in range(3)],
            "max": [round(max(point[i] for point in corners), 4) for i in range(3)],
        },
        "variant_material": {
            "name": render_name,
            "article": None,
            "item_id": None,
            "thickness_mm": thickness,
            "thickness_status": "context",
            "decor_code": decor_code,
        },
        "decorative_context": True,
        "context_note": note,
    })


def build_real_kitchen_context_tree() -> dict:
    """Техника, столешница и фартук как явно помеченный декор-контекст."""
    tree: dict[str, Any] = {
        "job_id": "real-kitchen-02-context",
        "objects": [],
        "decorative_context": True,
    }
    normal = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    horizontal = ((1, 0, 0), (0, 0, 1), (0, 1, 0))
    _context_panel(
        tree, "context.fridge", "Холодильник (контекст)",
        "Техника: холодильник (контекст, не в смете)",
        (600, 1882, 600), (50, 0, 0), normal,
        render_name="Satin stainless steel", decor_code="appliance context",
        note="холодильник из исходной визуализации; в смету мебели не входит",
    )
    _context_panel(
        tree, "context.oven", "Духовка (контекст)",
        "Техника: духовка (контекст, не в смете)",
        (600, 600, 30), (1500, 110, 530), normal,
        render_name="Black glass appliance", decor_code="appliance context",
        note="духовка из исходной визуализации; в смету мебели не входит",
    )
    _context_panel(
        tree, "context.hob", "Варочная панель (контекст)",
        "Техника: варочная панель (контекст, не в смете)",
        (600, 500, 4), (1500, 840, 50), horizontal,
        render_name="Black glass appliance", decor_code="appliance context",
        note="варочная панель из исходной визуализации; в смету не входит",
    )
    _context_panel(
        tree, "context.hood", "Вытяжка (контекст)",
        "Техника: вытяжка (контекст, не в смете)",
        (400, 900, 300), (1400, 1400, 0), normal,
        render_name="Satin stainless steel", decor_code="appliance context",
        note="вытяжка из исходной визуализации; в смету мебели не входит",
    )
    _context_panel(
        tree, "context.countertop", "Столешница Grandex D315 (контекст)",
        "Столешница Grandex D315 (контекст, не в смете)",
        (3100, 600, 20), (700, 820, 0), horizontal,
        render_name="Grandex D315 acrylic stone", decor_code="D315",
        note="столешница исключена из КП мебели; показана как контекст",
    )
    _context_panel(
        tree, "context.backsplash", "Фартук (контекст)",
        "Фартук плитка (контекст, не в смете)",
        (3100, 660, 10), (700, 840, 0), normal,
        render_name="Teal backsplash tile", decor_code="interior context",
        note="фартук — отделка помещения, не мебель",
    )
    _context_panel(
        tree, "context.sink", "Мойка (контекст)",
        "Мойка (контекст, не в смете)",
        (400, 250, 3), (3300, 842, 200), horizontal,
        render_name="Satin stainless steel", decor_code="appliance context",
        note="мойка исключена из КП мебели; показана как контекст",
    )
    _context_panel(
        tree, "context.faucet", "Смеситель (контекст)",
        "Смеситель (контекст, не в смете)",
        (20, 220, 20), (3600, 842, 100), normal,
        render_name="Satin stainless steel", decor_code="appliance context",
        note="смеситель исключён из КП мебели; показан как контекст",
    )
    return tree


def real_kitchen_spec(*, with_hardware: bool = True) -> BazisSpec:
    spec = tree_to_spec(build_real_kitchen_tree())
    spec.project = {
        "name": PROJECT_NAME, "number": "REAL-KITCHEN-02",
        "version": "reconstruction-1.0",
    }
    if with_hardware:
        spec.products[0]["extra_materials"] = [
            {
                "name": row["name"],
                "code": None,
                "quantity": row["quantity"],
                "unit": row["unit"],
                "price": None,
                "object_count": row["quantity"],
                "purchase_verified": True,
                "quantity_verified": False,
                "quantity_status": "unverified",
                "quantity_basis": "source_project_elements",
                "source": row["source"],
            }
            for row in SOURCE_HARDWARE
        ]
    return spec


def project_catalog(
    catalog: dict[str, list[dict]], *, confirmed_articles: tuple[str, ...] = ()
) -> dict[str, list[dict]]:
    """Проектная копия каталога без принудительной подмены характеристик.

    Ранее здесь артикулу CAT-00302 (LAMARTY однотон) дописывалась толщина
    16 мм по упоминанию в КП. Это меняло характеристику позиции прайса без
    подтверждения конкретного артикула. Теперь каталог возвращается как
    есть; решение о привязке принимает ``project_selections`` и только для
    артикула из явного списка подтверждений.
    """
    result = copy.deepcopy(catalog)
    confirmed = set(confirmed_articles)
    for rows in result.values():
        for row in rows:
            if any(
                str(row.get(key) or "") in confirmed
                for key in ("article", "sku", "internal_id", "manufacturer_sku")
            ):
                row["project_evidence"] = "артикул подтверждён для проекта отдельно"
    return result


def build_project_story_materials(source_stats: dict) -> dict:
    """Сводка для отчёта: что известно и что является реконструкцией."""
    return {
        "project": PROJECT_NAME,
        "reconstruction": True,
        "modules": [
            {
                "key": m.key, "name": m.name, "kind": m.kind,
                "x_mm": m.x_mm, "width_mm": m.width_mm,
                "height_mm": m.height_mm, "depth_mm": m.depth_mm,
                "doors": m.doors, "drawers": m.drawers,
                "shelves": m.shelves, "evidence": m.evidence,
            }
            for m in MODULES
        ],
        "assumptions": list(RECONSTRUCTION_ASSUMPTIONS),
        "source_stats": source_stats,
        "hardware": [dict(row) for row in SOURCE_HARDWARE],
    }


def project_selections(
    catalog: dict[str, list[dict]], *, confirmed_articles: tuple[str, ...] = ()
) -> dict[str, Any]:
    """Зафиксированные выборы проекта без перебора комплектаций.

    Позиция прайса попадает в выбор только если:
    * её артикул явно подтверждён для проекта (``confirmed_articles``);
    * её собственные характеристики уже совместимы с CAD (толщина, единица,
      формат, направление текстуры) — характеристики не переписываются.
    Остальные роли намеренно пусты: FIRMAX/EVOGLOSS 19 мм в текущем прайсе
    не сопоставлены, поэтому подменять их другими брендами/толщинами нельзя.
    """
    from app.services.variant_catalog import Selection, canonical_entries

    resolved = project_catalog(catalog, confirmed_articles=confirmed_articles)
    row = next(
        (item for item in resolved.get("ldsp", []) if item.get("id") == 302),
        None,
    )
    confirmed = set(confirmed_articles)
    article_ids = {
        str((row or {}).get(key) or "")
        for key in ("article", "sku", "internal_id", "manufacturer_sku")
    } - {""}
    article = next(iter(sorted(article_ids)), "")
    is_confirmed = bool(article_ids & confirmed)
    entry = (
        canonical_entries([row], "ldsp")[0]
        if row and is_confirmed
        else None
    )
    selections: dict[str, Any] = {
        role: Selection(entry=None, compatibility="missing")
        for role in ("ldsp", "edge", "facades", "hinges", "drawers", "handles")
    }
    if entry is not None:
        if entry.thickness_mm is not None and abs(entry.thickness_mm - 16.0) <= 0.01:
            selections["ldsp"] = Selection(
                entry=entry, compatibility="verified",
                matched_by="confirmed_article",
                warnings=(),
            )
        else:
            selections["ldsp"] = Selection(
                entry=None, compatibility="mismatch",
                matched_by="confirmed_article",
                warnings=(
                    (
                        f"артикул {article} подтверждён, но толщина позиции "
                        f"{entry.thickness_mm!r} не равна 16 мм; "
                        "характеристика прайса не переписывается"
                    ),
                ),
            )
    return selections


def estimate_real_kitchen(
    catalog: dict[str, list[dict]],
    policy: Any,
    *,
    confirmed_articles: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Смета реального проекта существующим ядром `tier_estimate`."""
    from app.services.bazis_tier_estimate import tier_estimate

    resolved = project_catalog(catalog, confirmed_articles=confirmed_articles)
    spec = real_kitchen_spec()
    row = tier_estimate(
        spec,
        tier_key="base",
        catalog=resolved,
        hardware_counts={},
        job_id="real-kitchen-02",
        selections=project_selections(
            catalog, confirmed_articles=confirmed_articles
        ),
        policy=policy,
    )
    row["tier"] = "real"
    row["name"] = PROJECT_NAME
    row["project_evidence"] = list(RECONSTRUCTION_ASSUMPTIONS)
    return row
