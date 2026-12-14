"""Loss-aware import of CAD tree evidence, not a certified purchase BOM."""

from __future__ import annotations

import math
import re
from collections import Counter
from copy import deepcopy

from app.services.bazis_spec import BazisSpec

HARDWARE = ("евровинт", "саморез", "петля", "ручк", "опора", "газлифт",
            "направляющ", "демпфер", "уголок", "крепеж", "крепёж")
SHEET = ("лдсп", "ldsp", "лдвп", "хдф", "hdf", "мдф", "mdf", "дсп", "фанера")
EDGE_CODE = re.compile(r"\bK(\d{2})x(\d+)(?:\b|-)", re.IGNORECASE)
DRAWER_WIDTH = re.compile(r"[хx]\s*(\d{3,4})", re.IGNORECASE)
DRAWER_HEIGHT = re.compile(r"[hн]\s*(\d{2,3})", re.IGNORECASE)


def _number(value: object, *, positive: bool = True) -> float | None:
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    if positive and value <= 0:
        return None
    return float(value)


def _extent(bounds: object) -> tuple[float, float, float] | None:
    if not isinstance(bounds, dict):
        return None
    low, high = bounds.get("min"), bounds.get("max")
    if not (isinstance(low, list) and isinstance(high, list)
            and len(low) == 3 and len(high) == 3):
        return None
    try:
        sizes = [float(high[i]) - float(low[i]) for i in range(3)]
    except (TypeError, ValueError):
        return None
    if any(size <= 0 or not math.isfinite(size) for size in sizes):
        return None
    return sizes[0], sizes[1], sizes[2]


def _edges(item: dict, label: str, warnings: list[str]) -> list[dict] | None:
    butts = item.get("butts")
    if not isinstance(butts, list):
        warnings.append(f"{label}: нет подтверждённого списка кромок")
        return None
    contour = item.get("contour")
    contour = contour if isinstance(contour, list) else []
    edges = []
    for butt in butts:
        if not isinstance(butt, dict):
            warnings.append(f"{label}: некорректная запись кромки")
            continue
        elem = butt.get("elem")
        length = None
        if type(elem) is int and 0 <= elem < len(contour) and isinstance(contour[elem], dict):
            length = _number(contour[elem].get("len"))
        if length is None:
            warnings.append(f"{label}: кромка без длины из контура")
        width = _number(butt.get("width"))
        thickness = _number(butt.get("thickness"))
        nominal = EDGE_CODE.search(str(butt.get("material") or ""))
        inferred = ({"width_mm": float(nominal[2]), "thickness_mm": int(nominal[1]) / 10}
                    if nominal and int(nominal[1]) and int(nominal[2]) else None)
        if width is None or thickness is None:
            warnings.append(f"{label}: размер кромки API не подтверждён")
        if inferred and any(actual is not None and abs(actual - inferred[key]) > 0.001
                            for key, actual in (("width_mm", width), ("thickness_mm", thickness))):
            warnings.append(f"{label}: размер кромки расходится с кодом материала")
        edges.append({"side": elem, "name": butt.get("material"), "code": None,
                      "length_mm": length, "width_mm": width, "thickness_mm": thickness,
                      "nominal_from_code": inferred, "sign": butt.get("sign"),
                      # Решение по артикулу, принятое один раз при сборке
                      # вариантной конструкции. Повторно его не выбираем.
                      "variant_edge": deepcopy(butt.get("variant_edge")),
                      "source": deepcopy(butt)})
    return edges


def tree_to_spec(tree: dict) -> BazisSpec:
    # A tree does not establish purchase quantities, machining completeness or
    # the equivalence of a native BAZIS specification. Never certify it here.
    warnings = ["Дерево БАЗИС: закупочная спецификация и технологические операции не подтверждены"]
    panels, inventory = [], []
    hardware: Counter[str] = Counter()
    objects = tree.get("objects")
    if not isinstance(objects, list):
        warnings.append("нет исходного дерева объектов")
        objects = []
    # A facade assembly can contain "ручка" in its name but is not
    # itself a handle or a procurement unit. Keep its actual children.
    parent_paths = set()
    for item in objects:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            path = item["path"]
            while "." in path:
                path = path.rsplit(".", 1)[0]
                parent_paths.add(path)
    # Готовые (заводские) системы ящиков: короб и всё его содержимое нельзя
    # считать панелями ЛДСП и нельзя растягивать при изменении ширины модуля.
    drawer_paths = {
        item["path"] for item in objects
        if isinstance(item, dict) and isinstance(item.get("path"), str)
        and "короб ящика" in str(item.get("name") or "").casefold()
    }
    paths = set()
    for index, item in enumerate(objects):
        if not isinstance(item, dict):
            warnings.append(f"объект {index}: некорректная запись")
            inventory.append({"index": index, "classification": "invalid", "source": deepcopy(item)})
            continue
        name = str(item.get("name") or "")
        material = str(item.get("material") or "")
        path = item.get("path")
        label = f"{name} [{path or index}]"
        if isinstance(path, str) and path:
            if path in paths:
                warnings.append(f"{label}: повтор идентификатора объекта")
            paths.add(path)
        else:
            warnings.append(f"{label}: нет идентификатора объекта")
        w, h, t = (_number(item.get(key)) for key in ("w", "h", "thickness"))
        signed_t = _number(item.get("thickness"), positive=False)
        low = material.casefold()
        # Do not discard black LDSP merely because its decor contains 'чёрный'.
        profile = (signed_t is not None and signed_t < 0) or "профиль" in name.casefold()
        profile = profile or (low in {"хром", "чёрный", "черный", "металл"})
        box_path = next((p for p in drawer_paths if path == p), None) if isinstance(path, str) else None
        box_parent = next(
            (p for p in drawer_paths
             if isinstance(path, str) and path.startswith(p + ".")),
            None,
        )
        # Кандидат — только внешний короб; вложенные короба и панели — его
        # компоненты, иначе один ящик посчитался бы несколько раз.
        box = box_path is not None and box_parent is None
        if profile:
            classification = "profile_candidate"
        elif box:
            classification = "drawer_system_candidate"
            width_match = DRAWER_WIDTH.search(name)
            height_match = DRAWER_HEIGHT.search(name)
            extent = _extent(item.get("bounds_mm"))
            inventory.append({
                "index": index,
                "classification": classification,
                "source": deepcopy(item),
                "nominal_width_mm": int(width_match.group(1)) if width_match else None,
                "height_mm": int(height_match.group(1)) if height_match else None,
                "installation_width_mm": extent[0] if extent else None,
                "installation_height_mm": extent[1] if extent else None,
                "installation_depth_mm": extent[2] if extent else None,
                "resizable": False,
                "factory_system": True,
            })
            continue
        elif box_parent is not None:
            classification = "drawer_system_component"
            inventory.append({
                "index": index,
                "classification": classification,
                "source": deepcopy(item),
                "parent_factory_system": box_parent,
                "resizable": False,
            })
            continue
        elif w is not None and h is not None and t is not None:
            classification = "panel_candidate"
            if not material:
                warnings.append(f"{label}: материал не указан")
            holes = item.get("holes")
            holes = deepcopy(holes) if isinstance(holes, list) else None
            if holes is None:
                warnings.append(f"{label}: сверловка не выгружена")
            elif any(not isinstance(hole, dict) or _number(hole.get("d")) is None
                     or _number(hole.get("depth")) is None for hole in holes):
                warnings.append(f"{label}: неполная запись отверстия")
            orientation = item.get("texture_orientation")
            if orientation is None:
                warnings.append(f"{label}: направление текстуры не выгружено")
            panels.append({"type": "Панель", "name": name, "code": item.get("code"),
                           "part_code": item.get("part_code"), "source_path": path,
                           "source_index": index, "material": material or None,
                           "length_mm": w, "width_mm": h, "thickness_mm": t,
                           "quantity": 1, "texture_orientation": orientation,
                           "edges": _edges(item, label, warnings), "holes": holes,
                           "contour": deepcopy(item.get("contour")), "extra_materials": [],
                           "variant_material": deepcopy(item.get("variant_material")),
                           "operations": [], "purchase_verified": False})
        elif (re.match(r"^\s*(?:шн|шв|шп)\s+фасад\b", name, re.IGNORECASE)
              and (path in parent_paths if isinstance(path, str) else False)):
            classification = "facade_assembly_candidate"
            # Retained as structural evidence; never infer its material,
            # hardware quantity or purchase cost from the assembly label.
        elif any(word in name.casefold() for word in HARDWARE):
            classification = "hardware_candidate"
            hardware[name] += 1
        elif any(word in low for word in SHEET) or any(value is not None for value in (w, h, t)):
            classification = "unresolved_geometry"
            warnings.append(f"{label}: неполная геометрия")
        else:
            classification = "unclassified"
        inventory.append({"index": index, "classification": classification, "source": deepcopy(item)})
    if not panels:
        warnings.append("нет листовых панелей")
    product = {"name": "BAZIS tree", "article": None, "position": None, "quantity": 1,
               "panels": panels, "extra_materials": [
                   {"name": name, "code": None, "quantity": None, "unit": None,
                    "price": None, "object_count": count, "purchase_verified": False}
                   for name, count in hardware.items()],
               "operations": [], "object_inventory": inventory,
               "classification_counts": dict(Counter(row["classification"] for row in inventory))}
    return BazisSpec(project={"name": "BAZIS tree", "number": None, "version": "tree"},
                     products=[product], warnings=warnings)
