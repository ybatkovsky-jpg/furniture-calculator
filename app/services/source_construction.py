"""Источниковая конструкция из деталировки PRO100.

Модель хранит точные панели из `details.txt` (размеры, толщину,
количество, материал) и умеет собирать из них дерево для проверки
материалов/раскроя. Это не подмена библиотечного B3D: исходные панели
сохраняются как есть и доступны для сравнения.
"""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.services.importing.pro100_importer import parse_details_line

FURNITURE_FAMILIES = {"ldsp", "hdf", "facade", "glass", "stone", "unknown"}


def material_family(material: str) -> str:
    value = str(material or "").casefold()
    if any(
        token in value for token in (
            "техника", "мойк", "духов", "вароч", "холодил",
            "вытяж", "посудом", "стиральн", "сушильн",
        )
    ):
        return "equipment"
    if any(
        token in value for token in (
            "искусственный камень", "камень", "кварц", "столешниц",
        )
    ):
        return "stone"
    if any(token in value for token in ("покрытия", "металл")):
        return "other"
    if any(token in value for token in ("стекл", "gls", "glass")):
        return "glass"
    if any(token in value for token in ("хдф", "лдвп", "двп", "hdf", "ldvp")):
        return "hdf"
    if any(
        token in value for token in (
            "фасад", "f/", "мдф", "лмдф", "egger", "agt", "ivego",
            "evosoft", "evogloss", "eterno", "sm`art", "emdiway",
            "цвета",
        )
    ):
        return "facade"
    if any(token in value for token in ("лдсп", "ldsp", "lamarty")):
        return "ldsp"
    return "unknown"


def load_source_panels(details_path: str | Path) -> list[dict[str, Any]]:
    path = Path(details_path)
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(),
        start=1,
    ):
        parsed = parse_details_line(line.lstrip("\ufeff"))
        if not parsed:
            continue
        thickness = float(parsed.get("thickness_mm") or 0)
        width = float(parsed.get("width_mm") or 0)
        height = float(parsed.get("height_mm") or 0)
        material = str(parsed.get("material") or "")
        if not (
            2 <= thickness <= 60
            and 0 < width <= 3200
            and 0 < height <= 3200
            and not material.startswith("Покрытия")
        ):
            continue
        family = material_family(material)
        if (
            family == "facade"
            and "цвета" in material.casefold()
            and thickness <= 16
        ):
            family = "ldsp"
        rows.append({
            "line": line_number,
            "name": str(parsed.get("name") or "").strip(),
            "width_mm": round(width, 2),
            "height_mm": round(height, 2),
            "thickness_mm": round(thickness, 2),
            "quantity": int(parsed.get("quantity") or 0),
            "material": material,
            "family": family,
            "area_m2": round(
                width * height * int(parsed.get("quantity") or 0)
                / 1_000_000,
                5,
            ),
        })
    return rows


def load_source_profiles(details_path: str | Path) -> list[dict[str, Any]]:
    """Профили PRO100 (GOLA и т.п.) не проходят фильтр толщины панелей."""
    path = Path(details_path)
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(),
        start=1,
    ):
        parsed = parse_details_line(line.lstrip("\ufeff"))
        if not parsed:
            continue
        name = str(parsed.get("name") or "").strip()
        if "профиль" not in name.casefold() and "gola" not in name.casefold():
            continue
        dimensions = [
            float(parsed.get("width_mm") or 0),
            float(parsed.get("height_mm") or 0),
            float(parsed.get("thickness_mm") or 0),
        ]
        rows.append({
            "line": line_number,
            "name": name,
            "width_mm": round(dimensions[0], 2),
            "height_mm": round(dimensions[1], 2),
            "thickness_mm": round(dimensions[2], 2),
            "length_mm": round(max(dimensions), 2),
            "quantity": int(parsed.get("quantity") or 0),
            "material": str(parsed.get("material") or ""),
        })
    return rows


def load_materials_report(path: str | Path) -> list[dict[str, Any]]:
    """PRO100 materials.txt: материал, количество, единица."""
    target = Path(path)
    rows: list[dict[str, Any]] = []
    if not target.is_file():
        return rows
    for line in target.read_text(
        encoding="utf-8", errors="replace"
    ).splitlines():
        parts = [part.strip() for part in line.lstrip("\ufeff").split("\t")]
        if len(parts) < 3 or not parts[0]:
            continue
        try:
            quantity = float(parts[1].replace(",", "."))
        except ValueError:
            continue
        rows.append({
            "name": parts[0],
            "quantity": quantity,
            "unit": parts[2],
        })
    return rows


def load_elements_report(path: str | Path) -> list[dict[str, Any]]:
    """PRO100 elements.txt: наименование и количество фурнитуры."""
    target = Path(path)
    rows: list[dict[str, Any]] = []
    if not target.is_file():
        return rows
    for line in target.read_text(
        encoding="utf-8", errors="replace"
    ).splitlines():
        parts = [part.strip() for part in line.lstrip("\ufeff").split("\t")]
        if len(parts) < 2 or not parts[0]:
            continue
        try:
            quantity = float(parts[1].replace(",", "."))
        except ValueError:
            continue
        rows.append({"name": parts[0], "quantity": quantity})
    return rows


def source_panel_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_family: dict[str, float] = defaultdict(float)
    by_thickness: dict[str, float] = defaultdict(float)
    pieces = 0
    for row in rows:
        by_family[row["family"]] += row["area_m2"]
        by_thickness[str(row["thickness_mm"])] += row["area_m2"]
        pieces += int(row["quantity"])
    furniture_area = sum(
        row["area_m2"] for row in rows
        if row["family"] in FURNITURE_FAMILIES
    )
    expected_sheets = (
        math.ceil(furniture_area * 1.3 / 5.796)
        if furniture_area else 0
    )
    return {
        "rows": len(rows),
        "pieces": pieces,
        "area_m2": round(furniture_area, 4),
        "by_family": {
            key: round(value, 4)
            for key, value in sorted(by_family.items())
        },
        "by_thickness": {
            key: round(value, 4)
            for key, value in sorted(by_thickness.items())
        },
        "expected_sheets_5_796_m2": expected_sheets,
    }


def source_panel_tree(
    rows: list[dict[str, Any]], *, project_name: str = "source"
) -> dict[str, Any]:
    """Дерево панелей, пригодное для `library_tree_to_spec`."""
    panels = []
    for row in rows:
        if row["family"] not in FURNITURE_FAMILIES:
            continue
        material = row["material"]
        family = row["family"]
        thickness = row["thickness_mm"]
        # Приводим только тип/толщину к библиотечному материалу, размеры
        # исходных панелей не меняем.
        if family == "ldsp":
            alias = "ЛДСП 16мм\rLDSP/16"
        elif family == "hdf":
            alias = "ЛДВП 04мм\rLDVP/04"
        elif family == "facade":
            alias = (
                "Фасад 16мм\rF/16" if thickness <= 16
                else "Фасад 19мм\rF/19" if thickness >= 19
                else "Фасад 18мм\rF/18"
            )
        else:
            alias = material
        for index in range(int(row["quantity"])):
            panels.append({
                "index": len(panels),
                "name": row["name"] or f"panel-{row['line']}-{index}",
                "material": alias,
                "w": row["width_mm"],
                "h": row["height_mm"],
                "t": thickness,
                "source_line": row["line"],
                "source_material": material,
                "source_quantity_index": index,
            })
    return {
        "module_id": project_name,
        "panels": panels,
        "leaves": [],
        "hardware": [],
        "source_note": "PRO100 details; размеры и количество исходные",
    }


__all__ = [
    "FURNITURE_FAMILIES",
    "load_elements_report",
    "load_materials_report",
    "load_source_panels",
    "material_family",
    "source_panel_summary",
    "source_panel_tree",
]
