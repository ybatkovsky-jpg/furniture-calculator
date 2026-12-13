"""Импорт дерева БАЗИС в структуру BazisSpec без штатного XML."""

from __future__ import annotations

from app.services.bazis_spec import BazisSpec

NON_SHEET = ("хром", "чёрный", "черный", "металл")
HARDWARE = ("евровинт", "саморез", "петля", "ручк", "опора", "газлифт")


def _panel(item: dict) -> dict:
    edges = []
    contour = item.get("contour") or []
    for butt in item.get("butts") or []:
        elem = butt.get("elem")
        length = None
        if isinstance(elem, int) and 0 <= elem < len(contour):
            length = contour[elem].get("len")
        edges.append(
            {
                "side": elem,
                "name": butt.get("material"),
                "code": None,
                "length_mm": length,
                "width_mm": butt.get("width"),
                "thickness_mm": butt.get("thickness"),
            }
        )
    return {
        "type": "Панель",
        "name": item.get("name"),
        "code": None,
        "part_code": None,
        "length_mm": item.get("w"),
        "width_mm": item.get("h"),
        "thickness_mm": item.get("thickness"),
        "quantity": 1,
        "texture_orientation": None,
        "edges": edges,
        "extra_materials": [],
        "operations": [],
    }


def tree_to_spec(tree: dict) -> BazisSpec:
    panels: list[dict] = []
    materials: dict[str, int] = {}
    warnings: list[str] = []
    for item in tree.get("objects") or []:
        name = str(item.get("name") or "")
        material = str(item.get("material") or "")
        w = float(item.get("w") or 0)
        h = float(item.get("h") or 0)
        t = float(item.get("thickness") or 0)
        non_sheet = any(word in material.casefold() for word in NON_SHEET)
        if t > 0 and w > 0 and h > 0 and not non_sheet:
            panel = _panel(item)
            if any(edge["length_mm"] is None for edge in panel["edges"]):
                warnings.append(f"{name}: кромка без длины")
            panels.append(panel)
        elif any(word in name.casefold() for word in HARDWARE):
            materials[name] = materials.get(name, 0) + 1
    if not panels:
        warnings.append("нет листовых панелей")
    product = {
        "name": "BAZIS tree",
        "article": None,
        "position": None,
        "quantity": 1,
        "panels": panels,
        "extra_materials": [
            {"name": name, "code": None, "quantity": qty, "unit": "шт", "price": None}
            for name, qty in materials.items()
        ],
        "operations": [],
    }
    return BazisSpec(
        project={"name": "BAZIS tree", "number": None, "version": "tree"},
        products=[product],
        warnings=warnings,
    )
