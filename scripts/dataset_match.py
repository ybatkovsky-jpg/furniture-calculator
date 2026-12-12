"""Сопоставление проектов ПРО100 с книгами менеджера.

Ключ сопоставления — исходный путь `.sto` из `docs/pro100_reports_summary.json`:
у каждой выгрузки `details.txt` есть модель, а у модели — каталог проекта, где
лежит расчёт менеджера. Поэтому сравнение идёт не «по похожим словам», а по
одному и тому же каталогу; имя комнаты и бренд материала уточняют лист.

Ручные пары (проверенные человеком) читаются из `temp/manager_benchmark_pairs.json`
и имеют приоритет `verified`. Автосопоставление помечается `high/medium/low` и
не выдаётся за проверенное.

Результаты: приватный `temp/dataset_map.json` (пути и имена) и обезличенная
сводка `docs/dataset_map_summary.json`.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

logger = logging.getLogger("dataset_match")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

DEFAULT_SUMMARY = Path("docs") / "pro100_reports_summary.json"
DEFAULT_PROJECTS = Path("temp") / "pro100_projects.json"
DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_MANUAL = Path("temp") / "curated_pairs.json"
DEFAULT_OUT = Path("temp") / "dataset_map.json"
DEFAULT_PUBLIC = Path("docs") / "dataset_map_summary.json"

ROOMS = (
    ("кухн", "kitchen"),
    ("прихож", "hallway"),
    ("санузел", "bath"),
    ("ванн", "bath"),
    ("гардероб", "wardrobe"),
    ("шкаф", "wardrobe"),
    ("стеллаж", "shelving"),
    ("кабинет", "office"),
    ("мед", "office"),
    ("гостин", "living"),
    ("спальн", "bedroom"),
    ("детск", "kids"),
    ("стол", "table"),
    ("тумб", "cabinet"),
    ("витрин", "display"),
    ("зеркал", "mirror"),
    ("лоджи", "balcony"),
    ("балкон", "balcony"),
)
BRANDS = ("egger", "lamarty", "agt", "emdiway", "eterno", "blum", "boyard", "ivego", "slotex")


def normalize(text: str) -> str:
    return re.sub(
        r"\s+",
        " ",
        "".join(ch if ch.isalnum() else " " for ch in str(text).replace("ё", "е").lower()),
    ).strip()


def rooms_of(text: str) -> set[str]:
    lowered = normalize(text)
    # «Кухня без верхних шкафов» — кухня, а не шкаф: кухня имеет приоритет.
    if "кухн" in lowered:
        return {"kitchen"}
    return {value for token, value in ROOMS if token in lowered}


def brands_of(text: str) -> set[str]:
    lowered = normalize(text)
    return {brand for brand in BRANDS if brand in lowered}


def score_sheet(project_stem: str, sheet_name: str, project_brands: set[str]) -> float:
    """Оценка листа: комната (0.5), похожесть имени (0.3), бренд (0.2)."""
    project_rooms = rooms_of(project_stem)
    sheet_rooms = rooms_of(sheet_name)
    if project_rooms and sheet_rooms and not (project_rooms & sheet_rooms):
        return 0.0
    room_score = 1.0 if project_rooms & sheet_rooms else 0.35
    similarity = SequenceMatcher(
        None, normalize(project_stem), normalize(sheet_name)
    ).ratio()
    brand_score = 1.0 if brands_of(sheet_name) & project_brands else 0.0
    return round(0.5 * room_score + 0.3 * similarity + 0.2 * brand_score, 3)


SHEET_AREA_M2 = 2800 * 2070 / 1_000_000


def geometry_consistency(project: dict[str, Any], sheet: dict[str, Any]) -> dict[str, float]:
    """Насколько лист менеджера физически сходится с деталировкой.

    Это проверка ТОЖДЕСТВА проекта, а не калибровка: сравниваются площадь
    16 мм, периметр торцов и число петель модели с тем, что менеджер посчитал
    для этого же помещения. Никакие коэффициенты здесь не подбираются.
    """
    area16 = project.get("by_thickness", {}).get("16", {}).get("area_m2", 0.0)
    perimeter16 = project.get("by_thickness", {}).get("16", {}).get("perimeter_m", 0.0)
    model_hinges = float(project.get("hinges_model") or 0)
    summary = sheet.get("summary", {})
    manager_ldsp = float(summary.get("ldsp") or 0)
    manager_edge = float(summary.get("edge") or 0)
    manager_hinges = float(summary.get("hinges") or 0)

    expected = math.ceil(area16 * 1.3 / SHEET_AREA_M2) if area16 else 0
    sheet_fit = 0.0
    if expected and manager_ldsp:
        sheet_fit = max(0.0, 1.0 - abs(manager_ldsp - expected) / expected)
    edge_fit = 0.0
    if perimeter16 and manager_edge:
        ratio = manager_edge / perimeter16
        edge_fit = max(0.0, 1.0 - abs(ratio - 0.85) / 0.6)
    hinge_fit = 0.0
    if model_hinges and manager_hinges:
        ratio = manager_hinges / model_hinges
        hinge_fit = max(0.0, 1.0 - abs(ratio - 1.0) / 1.2)
    return {
        "expected_sheets": float(expected),
        "sheet_fit": round(sheet_fit, 3),
        "edge_fit": round(edge_fit, 3),
        "hinge_fit": round(hinge_fit, 3),
    }



def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def manual_pairs(path: Path, projects: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Проверенные пары из локального файла: проект → книга + лист."""
    if not path.is_file():
        return {}
    by_folder = {project["folder"]: project for project in projects}
    pairs: dict[str, dict[str, Any]] = {}
    for row in load_json(path):
        details = Path(row.get("details", ""))
        folder = details.parent.name
        if folder not in by_folder:
            continue
        pairs[folder] = {
            "book": Path(row["xlsx"]).name,
            "book_relative": str(row["xlsx"]),
            "sheet": row["sheet"],
        }
    return pairs


def build_map(
    summary: list[dict[str, Any]],
    projects: list[dict[str, Any]],
    books: list[dict[str, Any]],
    manual: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    source_by_folder = {
        Path(item["file"]).stem: Path(item["file"]) for item in summary
    }
    books_by_dir: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for book in books:
        books_by_dir[str(Path(book["path"]).parent)].append(book)

    rows: list[dict[str, Any]] = []
    for project in projects:
        folder = project["folder"]
        source = source_by_folder.get(folder)
        project_brands = {name.casefold() for name in project.get("by_brand", {})}
        project_brands &= set(BRANDS)
        candidates = []
        book_scope = books_by_dir.get(str(source.parent), []) if source else []
        fallback_scope = not book_scope
        if fallback_scope:
            # Каталога с расчётом нет — ищем по всем книгам, но строго.
            book_scope = books
        newest = max(
            (book.get("mtime", "") for book in book_scope), default=""
        )
        for book in book_scope:
            for sheet in book["sheets"]:
                if fallback_scope:
                    folder_similarity = SequenceMatcher(
                        None, normalize(folder), normalize(str(Path(book["path"]).parent))
                    ).ratio()
                    if folder_similarity < 0.6:
                        continue
                score = score_sheet(
                    source.stem if source else folder,
                    sheet["sheet"],
                    project_brands,
                )
                if score <= 0:
                    continue
                consistency = geometry_consistency(project, sheet)
                brand_fit = 1.0 if brands_of(sheet["sheet"]) & project_brands else 0.0
                recency = 1.0 if book.get("mtime") == newest else 0.0
                combined = round(
                    0.28 * score
                    + 0.34 * consistency["sheet_fit"]
                    + 0.16 * consistency["edge_fit"]
                    + 0.10 * consistency["hinge_fit"]
                    + 0.07 * brand_fit
                    + 0.05 * recency,
                    3,
                )
                candidates.append(
                    {
                        "score": score,
                        "combined": combined,
                        "consistency": consistency,
                        "book": book["name"],
                        "book_mtime": book.get("mtime"),
                        "book_relative": book["path"],
                        "sheet": sheet["sheet"],
                        "manager": {
                            "ldsp": sheet["summary"].get("ldsp"),
                            "edge": sheet["summary"].get("edge"),
                            "hinges": sheet["summary"].get("hinges"),
                            "hinge_sets": sheet["summary"].get("hinge_sets"),
                            "hinges_physical": sheet["summary"].get("hinges_physical"),
                            "hdf": sheet["summary"].get("hdf"),
                            "cost_price": sheet["totals"].get("cost_price"),
                            "cash": sheet["totals"].get("cash"),
                            "noncash": sheet["totals"].get("noncash"),
                        },
                    }
                )
        candidates.sort(key=lambda item: (-item["combined"], -item["score"]))
        chosen = manual.get(folder)
        if chosen:
            matched = next(
                (
                    item
                    for item in candidates
                    if item["book"] == chosen["book"] and item["sheet"] == chosen["sheet"]
                ),
                {
                    "score": 1.0,
                    "combined": 1.0,
                    "book": chosen["book"],
                    "book_relative": chosen["book_relative"],
                    "sheet": chosen["sheet"],
                    "manager": {},
                },
            )
            confidence = "verified"
        elif candidates and candidates[0]["combined"] >= 0.75:
            matched = candidates[0]
            confidence = "high"
        elif candidates and candidates[0]["combined"] >= 0.55:
            matched = candidates[0]
            confidence = "medium"
        elif candidates:
            matched = candidates[0]
            confidence = "low"
        else:
            matched = None
            confidence = "none"

        rows.append(
            {
                "project": folder,
                "source": str(source) if source else None,
                "source_dir": str(source.parent) if source else None,
                "duplicate": not bool(project.get("unique", True)),
                "duplicate_of": project.get("duplicate_of"),
                "confidence": confidence,
                "matched": matched,
                "alternatives": [
                    item for item in candidates[1:6] if item["combined"] >= 0.45
                ],
            }
        )
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = defaultdict(int)
    for row in rows:
        counts[row["confidence"]] += 1
    with_manager = sum(
        1
        for row in rows
        if (row.get("matched") or {}).get("manager", {}).get("ldsp")
    )
    return {
        "projects": len(rows),
        "unique_projects": sum(1 for row in rows if not row["duplicate"]),
        "duplicate_projects": sum(1 for row in rows if row["duplicate"]),
        "with_source_path": sum(1 for row in rows if row["source"]),
        "confidence": dict(counts),
        "matched_with_manager_ldsp": with_manager,
        "matched_unique_with_manager_ldsp": sum(
            1
            for row in rows
            if not row["duplicate"]
            and (row.get("matched") or {}).get("manager", {}).get("ldsp")
        ),
        "with_alternatives": sum(1 for row in rows if row["alternatives"]),
        "note": (
            "Пары с confidence=verified подтверждены человеком; high/medium/low — "
            "автосопоставление по каталогу .sto, комнате и бренду. Числа приёмки "
            "считаются только по verified и без дублей деталировки."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сопоставление проектов и книг")
    parser.add_argument("--summary", default=str(DEFAULT_SUMMARY))
    parser.add_argument("--projects", default=str(DEFAULT_PROJECTS))
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--manual", default=str(DEFAULT_MANUAL))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--public", default=str(DEFAULT_PUBLIC))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    projects = load_json(Path(args.projects))
    books = load_json(Path(args.books))
    summary = load_json(Path(args.summary))
    manual = manual_pairs(Path(args.manual), projects)
    rows = build_map(summary, projects, books, manual)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    public = summarize(rows)
    public_path = Path(args.public)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.write_text(
        json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Сопоставлено: %s", json.dumps(public, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
