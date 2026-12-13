"""Метрики выгрузок ПРО100 для сверки с расчётами менеджера.

Из каждого каталога экспорта читаются:

* `details.txt` — панели: площадь, штуки, периметр (по толщине и материалу);
* `materials.txt` — собственные итоги ПРО100: площадь (м²), штуки, длина (м);
* `elements.txt` — фурнитура модели (петли, направляющие, ящики).

Важно: периметр — это геометрия всех торцов, а не «кромка по факту».
Часть торцов не кромят, поэтому `perimeter_m` — верхняя оценка, а не истина.
Скрипт это фиксирует, а не выдаёт за расход.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\pro100_dataset.py --root docs/pro100_reports
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

logger = logging.getLogger("pro100_dataset")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

DEFAULT_ROOT = Path("docs/pro100_reports")
DEFAULT_OUT = Path("temp") / "pro100_projects.json"

BRANDS = ("egger", "lamarty", "томлес", "томлесдрев", "slotex", "emd iway", "emd iway")
HINGE_WORDS = ("петл", "петел")
DRAWER_WORDS = ("tandembox", "legrabox", "movento", "направляющ", "blumotion")


def count_drawer_systems(elements: list[dict]) -> int:
    """Число ящичных систем, а не сумма их компонентов.

    Один ящик в PRO100 — это несколько строк (направляющая, царга, держатели,
    фасад, ручка). Считать все строки нельзя: получалось 12 «ящиков» вместо 2.
    """
    systems: float = 0.0
    rail_lines = 0
    fallback: float = 0.0
    for item in elements:
        name = normalize(item["name"]).casefold()
        quantity = float(item.get("quantity") or 0)
        if "направляющ" in name or "полоз" in name:
            rail_lines += 1
            systems += quantity
        elif "царга" in name:
            fallback += quantity
    if rail_lines:
        return int(round(systems))
    return int(round(fallback))


def normalize(text: object) -> str:
    value = str(text or "").replace("ё", "е").replace("Ё", "Е")
    return re.sub(r"\s+", " ", value).strip()


def brand_of(material: str) -> str:
    lowered = normalize(material).casefold()
    if "egger" in lowered or "эггер" in lowered:
        return "EGGER"
    if "lamarty" in lowered or "ламарти" in lowered:
        return "LAMARTY"
    if "томлес" in lowered:
        return "TOMILES"
    if "slotex" in lowered or "слотекс" in lowered:
        return "SLOTEX"
    if "emdiway" in lowered:
        return "EMDIWAY"
    return "OTHER"


def kind_of(material: str) -> str:
    lowered = normalize(material).casefold()
    if "хдф" in lowered or "лхдф" in lowered or "hdf" in lowered:
        return "hdf"
    if "лдсп" in lowered:
        return "ldsp"
    if "мдф" in lowered or "фасад" in lowered:
        return "mdf"
    return "other"


def _empty() -> dict[str, float]:
    return {"area_m2": 0.0, "pieces": 0.0, "perimeter_m": 0.0}


def _add(bucket: dict[str, float], width: float, height: float, quantity: float) -> None:
    bucket["area_m2"] += width * height * quantity / 1_000_000
    bucket["pieces"] += quantity
    bucket["perimeter_m"] += 2 * (width + height) * quantity / 1000


def _round_bucket(bucket: dict[str, float]) -> dict[str, float]:
    return {
        "area_m2": round(bucket["area_m2"], 6),
        "pieces": round(bucket["pieces"], 3),
        "perimeter_m": round(bucket["perimeter_m"], 3),
    }


def parse_materials(path: Path) -> list[dict[str, Any]]:
    """`materials.txt`: имя, значение, единица (значения с запятой)."""
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        name, raw_value, unit = normalize(parts[0]), parts[1], normalize(parts[2])
        try:
            value = float(raw_value.replace(" ", "").replace(",", "."))
        except ValueError:
            continue
        rows.append({"name": name, "value": round(value, 4), "unit": unit})
    return rows


def parse_elements(path: Path) -> list[dict[str, Any]]:
    """`elements.txt`: название и количество (последняя колонка)."""
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name = normalize(parts[0])
        try:
            quantity = float(parts[-1].replace(",", ".").strip())
        except ValueError:
            continue
        if not name:
            continue
        rows.append({"name": name, "quantity": quantity})
    return rows


def summarize_project(folder: Path) -> dict[str, Any] | None:
    from app.services.importing.pro100_importer import parse_details_line

    details_path = folder / "details.txt"
    if not details_path.is_file():
        return None

    total = _empty()
    by_thickness: dict[str, dict[str, float]] = defaultdict(_empty)
    by_material: dict[str, dict[str, float]] = defaultdict(_empty)
    by_brand: dict[str, dict[str, float]] = defaultdict(_empty)
    by_brand16: dict[str, dict[str, float]] = defaultdict(_empty)
    kinds: dict[str, dict[str, float]] = defaultdict(_empty)
    panel_rows = 0
    detail_rows = 0
    for line in details_path.read_text(encoding="utf-8", errors="replace").splitlines():
        row = parse_details_line(line.lstrip("\ufeff"))
        if not row:
            continue
        detail_rows += 1
        if not row.get("is_panel"):
            continue
        panel_rows += 1
        width = float(row["width_mm"])
        height = float(row["height_mm"])
        quantity = float(row["quantity"])
        thickness = float(row["thickness_mm"])
        material = str(row.get("material") or "")
        key = f"{thickness:g}"
        _add(total, width, height, quantity)
        _add(by_thickness[key], width, height, quantity)
        if material:
            _add(by_material[material], width, height, quantity)
        _add(by_brand[brand_of(material)], width, height, quantity)
        if abs(thickness - 16.0) < 0.01:
            _add(by_brand16[brand_of(material)], width, height, quantity)
        _add(kinds[kind_of(material)], width, height, quantity)

    elements = parse_elements(folder / "elements.txt")
    materials = parse_materials(folder / "materials.txt")
    hinges_model = sum(
        item["quantity"]
        for item in elements
        if any(word in normalize(item["name"]).casefold() for word in HINGE_WORDS)
    )
    drawer_model = count_drawer_systems(elements)
    material_edge_m = sum(
        item["value"]
        for item in materials
        if item["unit"] == "м" and (
            "кромк" in normalize(item["name"]).casefold()
            or normalize(item["name"]).startswith("ЛДСП")
        )
    )
    material_area_m2 = sum(
        item["value"] for item in materials if item["unit"] == "м²"
    )
    material_pieces = sum(
        item["value"] for item in materials if item["unit"] == "шт"
    )

    digest = hashlib.sha256(details_path.read_bytes()).hexdigest()
    return {
        "folder": folder.name,
        "path": str(folder),
        "details_sha256": digest,
        "detail_rows": detail_rows,
        "panel_rows": panel_rows,
        "total": _round_bucket(total),
        "by_thickness": {
            key: _round_bucket(value) for key, value in sorted(
                by_thickness.items(), key=lambda kv: float(kv[0])
            )
        },
        "by_material": {
            key: _round_bucket(value) for key, value in sorted(
                by_material.items(), key=lambda kv: -kv[1]["area_m2"]
            )
        },
        "by_brand": {key: _round_bucket(value) for key, value in by_brand.items()},
        "by_brand_16": {
            key: _round_bucket(value) for key, value in by_brand16.items()
        },
        "by_kind": {key: _round_bucket(value) for key, value in kinds.items()},
        "elements": elements,
        "hinges_model": hinges_model,
        "drawer_systems_model": drawer_model,
        "materials": materials,
        "material_edge_m": round(material_edge_m, 3),
        "material_area_m2": round(material_area_m2, 3),
        "material_pieces": round(material_pieces, 3),
    }


def scan(root: Path) -> list[dict[str, Any]]:
    projects = []
    for details in sorted(root.rglob("details.txt")):
        summary = summarize_project(details.parent)
        if summary:
            projects.append(summary)

    # Одинаковые деталировки — это копии/ревизии, а не независимые проекты.
    # Для статистики берём по одной на sha256, но в манифесте оставляем все.
    seen: dict[str, str] = {}
    for project in projects:
        digest = project["details_sha256"]
        if digest in seen:
            project["unique"] = False
            project["duplicate_of"] = seen[digest]
        else:
            seen[digest] = project["folder"]
            project["unique"] = True
    return projects


def summarize(projects: list[dict[str, Any]]) -> dict[str, Any]:
    with_panels = [p for p in projects if p["panel_rows"]]
    unique = [p for p in projects if p.get("unique")]
    return {
        "projects": len(projects),
        "unique_projects": len(unique),
        "duplicate_projects": len(projects) - len(unique),
        "with_panels": len(with_panels),
        "with_hinges_model": sum(1 for p in projects if p["hinges_model"]),
        "with_drawer_systems": sum(1 for p in projects if p["drawer_systems_model"]),
        "panels": sum(p["panel_rows"] for p in projects),
        "pieces": int(sum(p["total"]["pieces"] for p in projects)),
        "area_m2": round(sum(p["total"]["area_m2"] for p in projects), 6),
        "perimeter_m": round(sum(p["total"]["perimeter_m"] for p in projects), 3),
        "unique_pieces": int(sum(p["total"]["pieces"] for p in unique)),
        "unique_area_m2": round(sum(p["total"]["area_m2"] for p in unique), 6),
        "unique_perimeter_m": round(
            sum(p["total"]["perimeter_m"] for p in unique), 3
        ),
        "thicknesses": dict(
            Counter(t for p in projects for t in p["by_thickness"]).most_common()
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Метрики выгрузок ПРО100")
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = Path(args.root)
    if not root.is_dir():
        logger.error("Каталог не найден: %s", root)
        return 1
    projects = scan(root)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(projects, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Сводка: %s", json.dumps(summarize(projects), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
