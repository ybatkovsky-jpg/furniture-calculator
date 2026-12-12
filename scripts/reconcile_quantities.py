"""Сверка количеств: ПРО100 (деталировка) против расчёта менеджера.

Для каждого сопоставленного проекта считаются ОДНИ И ТЕ ЖЕ метрики:

* листы ЛДСП: площадь+30 %, +20 %, параметрический +10 % и реальный раскрой
  Guillotine (с поворотом и без — для текстурных декоров);
* кромка: геометрический периметр торцов 16 мм против метров у менеджера;
* петли: фурнитура модели (`elements.txt`) против петель в расчёте.

Причины расхождения разложены по факторам, а не спрятаны в «коэффициент»:

* `aggregation` — в площадь попали тонкие фасады/ХДФ/зеркала/техника;
* `units` — листы против м², метры против погонных метров кромки;
* `format` — формат листа бренда (EGGER 2750×1830 = 5.03 м² против 2800×2070);
* `rounding` — округление по каждому декору отдельно, а не по общей площади;
* `grain` — запрет поворота текстурных деталей;
* `geometry` — кромятся не все четыре торца.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\pro100_dataset.py
    .\\venv\\Scripts\\python.exe scripts\\manager_workbooks.py
    .\\venv\\Scripts\\python.exe scripts\\dataset_match.py
    .\\venv\\Scripts\\python.exe scripts\\reconcile_quantities.py
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.domain.catalog import SHEET_FORMATS
from app.domain.material_methods import compare_material_methods
from app.domain.parts import Part
from app.services.importing.pro100_importer import parse_details_line

logger = logging.getLogger("reconcile_quantities")

DEFAULT_MAP = Path("temp") / "dataset_map.json"
DEFAULT_PROJECTS = Path("temp") / "pro100_projects.json"
DEFAULT_OUT = Path("temp") / "reconcile_quantities.json"
DEFAULT_PUBLIC = Path("docs") / "reconcile_quantities_summary.json"

SHEET_AREA_GENERIC = 2800 * 2070 / 1_000_000
TEXTURE_WORDS = ("текстур", "st9", "st10", "st15", "st16", "st30", "декор")


def ape(actual: float, reference: float) -> float:
    return abs(actual - reference) / reference if reference else 0.0


def aggregate(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 4),
        "median": round(statistics.median(ordered), 4),
        "max": round(ordered[-1], 4),
        "p95": round(ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))], 4),
    }


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def board_parts(details_path: Path) -> list[Part]:
    """Детали 16 мм (корпус) как `Part` для сравнения методов расхода."""
    parts: list[Part] = []
    for index, line in enumerate(
        details_path.read_text(encoding="utf-8", errors="replace").splitlines()
    ):
        row = parse_details_line(line.lstrip("\ufeff"))
        if not row or not row.get("is_panel"):
            continue
        if round(float(row["thickness_mm"]), 1) != 16.0:
            continue
        material = str(row.get("material") or "")
        parts.append(
            Part(
                id=f"p{index}",
                module_id="pro100",
                name=str(row.get("name") or f"panel_{index}"),
                material=material or "ЛДСП",
                width_mm=round(float(row["width_mm"])),
                height_mm=round(float(row["height_mm"])),
                thickness_mm=16.0,
                quantity=int(row["quantity"]),
                grain_direction=(
                    "length"
                    if any(word in material.casefold() for word in TEXTURE_WORDS)
                    else None
                ),
            )
        )
    return parts


def _brand(material: str) -> str:
    lowered = material.casefold()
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


def brand_sheets(parts: list[Part]) -> dict[str, Any]:
    """Площадь+30 % и листы по форматам брендов.

    Считается только 16 мм корпус: тонкие фасады, ХДФ и 18 мм сюда не
    попадают. Округление — по бренду, как закупает менеджер (партия одного
    декора не делится между брендами).
    """
    area_by_brand: dict[str, float] = {}
    for part in parts:
        area = part.width_mm * part.height_mm * part.quantity / 1_000_000
        area_by_brand[_brand(part.material)] = (
            area_by_brand.get(_brand(part.material), 0.0) + area
        )
    rows = []
    total = 0
    for brand, area in sorted(area_by_brand.items(), key=lambda kv: -kv[1]):
        if area <= 0.05:
            continue
        width, height = SHEET_FORMATS.get(
            brand.upper(), SHEET_FORMATS["LAMARTY"]
        )
        sheet_area = width * height / 1_000_000
        sheets = math.ceil(area * 1.3 / sheet_area) if sheet_area else 0
        rows.append(
            {
                "brand": brand,
                "area16_m2": round(area, 3),
                "sheet_width_mm": width,
                "sheet_height_mm": height,
                "sheets": sheets,
            }
        )
        total += sheets
    return {"rows": rows, "sheets": total}



def reconcile_project(row: dict[str, Any], project: dict[str, Any]) -> dict[str, Any] | None:
    matched = row.get("matched") or {}
    manager = matched.get("manager") or {}
    if not manager.get("ldsp"):
        return None
    details = Path(project["path"]) / "details.txt"
    if not details.is_file():
        return None
    parts = board_parts(details)
    if not parts:
        return None
    methods = compare_material_methods(parts, sheet_width_mm=2800, sheet_height_mm=2070)
    grain_locked = compare_material_methods(
        parts, sheet_width_mm=2800, sheet_height_mm=2070, grain_locked=True
    )
    by_brand = brand_sheets(parts)

    thickness16 = project.get("by_thickness", {}).get("16", {})
    area16 = float(thickness16.get("area_m2") or 0)
    perimeter16 = float(thickness16.get("perimeter_m") or 0)
    perimeter_16_18 = perimeter16 + float(
        project.get("by_thickness", {}).get("18", {}).get("perimeter_m") or 0
    )
    all_area = float(project.get("total", {}).get("area_m2") or 0)
    all_perimeter = float(project.get("total", {}).get("perimeter_m") or 0)

    method_by_name = {result.method: result.as_dict() for result in methods}
    grain_by_name = {result.method: result.as_dict() for result in grain_locked}

    manager_ldsp = float(manager["ldsp"])
    manager_edge = float(manager.get("edge") or 0)
    manager_hinges = float(manager.get("hinges") or 0)
    model_hinges = float(project.get("hinges_model") or 0)

    return {
        "project": project["folder"],
        "duplicate": not bool(project.get("unique", True)),
        "duplicate_of": project.get("duplicate_of"),
        "confidence": row["confidence"],
        "book": matched.get("book"),
        "sheet": matched.get("sheet"),
        "combined": matched.get("combined"),
        "geometry": {
            "area16_m2": round(area16, 3),
            "perimeter16_m": round(perimeter16, 3),
            "perimeter16_18_m": round(perimeter_16_18, 3),
            "all_area_m2": round(all_area, 3),
            "all_perimeter_m": round(all_perimeter, 3),
            "pieces16": thickness16.get("pieces"),
        },
        "methods": method_by_name,
        "methods_grain_locked": grain_by_name,
        "brand_sheets": by_brand,
        "manager": {
            "ldsp": manager_ldsp,
            "edge": manager_edge,
            "hinges": manager_hinges,
            "hdf": manager.get("hdf"),
            "cost_price": manager.get("cost_price"),
            "cash": manager.get("cash"),
        },
        "model": {
            "hinges": model_hinges,
            "drawer_systems": project.get("drawer_systems_model"),
            "edge_m_from_materials": project.get("material_edge_m"),
            "area_m2_from_materials": project.get("material_area_m2"),
        },
        "errors": {
            "area30_combined": round(ape(method_by_name["area+30%"]["sheets"], manager_ldsp), 4),
            "area20_combined": round(ape(method_by_name["area+20%"]["sheets"], manager_ldsp), 4),
            "param10_combined": round(
                ape(method_by_name["parametric+10%"]["sheets"], manager_ldsp), 4
            ),
            "nesting_rot": round(ape(method_by_name["nesting"]["sheets"], manager_ldsp), 4),
            "nesting_grain": round(
                ape(grain_by_name["nesting"]["sheets"], manager_ldsp), 4
            ),
            "brand_rounding": round(ape(by_brand["sheets"], manager_ldsp), 4),
            "edge_geometry": round(ape(perimeter16, manager_edge), 4) if manager_edge else None,
            "edge_geometry_16_18": round(
                ape(perimeter_16_18, manager_edge), 4
            ) if manager_edge else None,
            "edge_all_panels": round(ape(all_perimeter, manager_edge), 4)
            if manager_edge
            else None,
            "hinges_model": round(ape(model_hinges, manager_hinges), 4) if model_hinges and manager_hinges else None,
        },
    }


def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    # Одинаковые деталировки не должны попадать в статистику дважды.
    unique_cases = [case for case in cases if not case.get("duplicate")]
    duplicate_cases = len(cases) - len(unique_cases)
    cases = unique_cases

    def errors(key: str) -> list[float]:
        return [
            case["errors"][key]
            for case in cases
            if case["errors"].get(key) is not None
        ]

    return {
        "cases": len(cases),
        "duplicate_cases_excluded": duplicate_cases,
        "verified_or_high": sum(
            1 for case in cases if case["confidence"] in ("verified", "high")
        ),
        "sheets_error": {
            key: aggregate(errors(key))
            for key in (
                "area30_combined",
                "area20_combined",
                "param10_combined",
                "nesting_rot",
                "nesting_grain",
                "brand_rounding",
            )
        },
        "edge_error": aggregate(errors("edge_geometry")),
        "edge_error_16_18": aggregate(errors("edge_geometry_16_18")),
        "edge_error_all": aggregate(errors("edge_all_panels")),
        "hinges_error": aggregate(errors("hinges_model")),
        "note": (
            "Ошибки считаются только по сопоставленным кейсам; доля сопоставления "
            "и уверенность указаны в dataset_map_summary.json."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сверка количеств ПРО100 и менеджера")
    parser.add_argument("--map", default=str(DEFAULT_MAP))
    parser.add_argument("--projects", default=str(DEFAULT_PROJECTS))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--public", default=str(DEFAULT_PUBLIC))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = load_json(Path(args.map))
    projects = {project["folder"]: project for project in load_json(Path(args.projects))}

    cases = []
    for row in rows:
        project = projects.get(row["project"])
        if not project:
            continue
        case = reconcile_project(row, project)
        if case:
            cases.append(case)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    public = summarize(cases)
    public_path = Path(args.public)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.write_text(
        json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Кейсов: %s; сводка: %s", len(cases), json.dumps(public, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
