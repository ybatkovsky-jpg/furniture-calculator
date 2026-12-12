"""Инвентаризация эталонного датасета (production readiness, P0).

Задача скрипта — отделить проверяемые факты от предположений до того, как по
ним начнут «калибровать» движок:

* обойти каталоги проектов рекурсивно и посчитать каждый файл (sha256, размер);
* найти дубли и ревизии одной и той же работы;
* разделить роли: изображение/альбом, выгрузка ПРО100, расчёт менеджера (xlsx),
  КП/PDF, документы;
* в xlsx посчитать формулы, кэшированные значения, диапазоны, найти блок
  «РАСЧЁТ СТОИМОСТИ», признаки доставки/столешницы/монтажа/оплаты и даты;
* отдельно отметить риски: внешние ссылки, формулы без кэша, отсутствие
  итогов, «альтернативы»/опции;
* записать ПРИВАТНЫЙ манифест (пути, имена — только локально, по умолчанию в
  `temp/`) и ОБЕЗЛИЧЕННУЮ сводку (агрегаты без путей и имён) для Git.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\dataset_inventory.py --root Olga_project
    .\\venv\\Scripts\\python.exe scripts\\dataset_inventory.py --root . --skip-xlsx

Манифест в Git не кладётся: в путях есть имена клиентов.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("dataset_inventory")

DEFAULT_MANIFEST = Path("temp") / "dataset_inventory.json"
DEFAULT_SUMMARY = Path("docs") / "dataset_inventory_summary.json"

XLSX_SUFFIXES = {".xlsx", ".xlsm"}
ARCHIVE_SUFFIXES = {".zip", ".rar", ".7z"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

TOTAL_LABELS = (
    "итого",
    "себестоимость",
    "налич",
    "безнал",
    "монтаж",
    "изготовление",
    "прибыль",
)
PAYMENT_LABELS = ("налич", "безнал")
DELIVERY_LABELS = ("доставка",)
COUNTERTOP_LABELS = ("столешниц",)
OPTION_WORDS = ("альтернатив", "вариант", "опция")
COST_BLOCK_MARKERS = ("расчёт стоимости", "расчет стоимости")


@dataclass
class FileInfo:
    path: Path
    relative: str
    size: int
    mtime: str
    sha256: str
    role: str
    group: str
    pii_risk: bool = True
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "relative": self.relative,
            "size": self.size,
            "mtime": self.mtime,
            "sha256": self.sha256,
            "role": self.role,
            "group": self.group,
            "pii_risk": self.pii_risk,
            "extra": self.extra,
        }


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def classify(path: Path) -> str:
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix == ".sto" or suffix.startswith(".~"):
        return "pro100_model"
    if suffix in XLSX_SUFFIXES:
        return "manager_workbook"
    if suffix == ".xls":
        return "manager_workbook_legacy"
    if suffix == ".txt":
        if name == "details.txt":
            return "pro100_details"
        if name == "elements.txt":
            return "pro100_elements"
        if name == "materials.txt":
            return "pro100_materials"
        if name == "estimate.txt":
            return "pro100_estimate"
        return "text"
    if suffix == ".pdf":
        if "кп" in name or "kp" in name:
            return "quote_pdf"
        return "pdf_document"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in ARCHIVE_SUFFIXES:
        return "archive"
    if suffix in {".docx", ".doc"}:
        return "document"
    return "other"


def _cell_texts(row: tuple) -> list[str]:
    texts: list[str] = []
    for cell in row:
        value = getattr(cell, "value", None)
        if isinstance(value, str) and value.strip():
            texts.append(value.strip().lower())
    return texts


def _first_number(row: tuple) -> float | None:
    """Первое положительное число в строке (кэшированное значение)."""
    for cell in row:
        value = getattr(cell, "value", None)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value > 0:
            return round(float(value), 2)
    return None


def analyze_workbook(path: Path, *, max_rows: int = 20000) -> dict[str, Any]:
    """Формулы, кэш, диапазоны и признаки блока стоимости в xlsx."""
    from openpyxl import load_workbook

    result: dict[str, Any] = {
        "sheets": 0,
        "formula_cells": 0,
        "cached_formula_cells": 0,
        "uncached_formula_cells": 0,
        "cost_block_sheets": 0,
        "total_labels_found": {},
        "payment_method": False,
        "delivery": False,
        "countertop": False,
        "has_date_cells": False,
        "option_rows": 0,
        "external_links": 0,
        "dimensions": {},
        "totals": {},
        "read_error": "",
    }
    try:
        formulas = load_workbook(path, read_only=True, data_only=False)
        values = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 — отчёт не должен падать на битом файле
        result["read_error"] = f"{type(exc).__name__}: {exc}"
        return result

    try:
        result["sheets"] = len(formulas.sheetnames)
        result["dimensions"] = {
            name: str(formulas[name].calculate_dimension()) for name in formulas.sheetnames
        }
        result["external_links"] = len(getattr(formulas, "_external_links", []) or [])
        for sheet_name in formulas.sheetnames:
            sheet = formulas[sheet_name]
            sheet_values = values[sheet_name]
            cost_block = False
            for row_index, (row, value_row) in enumerate(
                zip(sheet.iter_rows(), sheet_values.iter_rows()), start=1
            ):
                if row_index > max_rows:
                    break
                texts = _cell_texts(row)
                if not cost_block and any(
                    marker in text for text in texts for marker in COST_BLOCK_MARKERS
                ):
                    cost_block = True
                    result["cost_block_sheets"] += 1
                if cost_block:
                    row_text = " ".join(texts)
                    for label in TOTAL_LABELS:
                        if label in row_text and label not in result["totals"]:
                            number = _first_number(value_row)
                            if number is not None:
                                result["totals"][label] = number
                            result["total_labels_found"][label] = 1
                    if any(
                        label in text for text in texts for label in PAYMENT_LABELS
                    ):
                        result["payment_method"] = True
                    if any(label in text for text in texts for label in DELIVERY_LABELS):
                        result["delivery"] = True
                    if any(
                        label in text for text in texts for label in COUNTERTOP_LABELS
                    ):
                        result["countertop"] = True
                    if any(
                        word in text for text in texts for word in OPTION_WORDS
                    ):
                        result["option_rows"] += 1
                for cell, value_cell in zip(row, value_row):
                    if isinstance(getattr(cell, "data_type", ""), str) and cell.data_type == "f":
                        result["formula_cells"] += 1
                        if getattr(value_cell, "value", None) is None:
                            result["uncached_formula_cells"] += 1
                        else:
                            result["cached_formula_cells"] += 1
                for cell in row:
                    value = getattr(cell, "value", None)
                    if isinstance(value, datetime):
                        result["has_date_cells"] = True
    finally:
        formulas.close()
        values.close()

    result["total_labels_found"] = sorted(result["total_labels_found"])
    result["cached_ratio"] = (
        round(
            result["cached_formula_cells"] / result["formula_cells"],
            4,
        )
        if result["formula_cells"]
        else 1.0
    )
    return result


def analyze_details(path: Path) -> dict[str, Any]:
    from app.services.importing import parse_details_line

    panel_rows = 0
    pieces = 0
    area = 0.0
    thicknesses: Counter = Counter()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        row = parse_details_line(line)
        # Только панели: строки с толщиной 2650 мм и «Покрытия\…» — это не
        # детали корпуса (стены/полосы), иначе площадь завышается в разы.
        if not row or not row.get("is_panel"):
            continue
        panel_rows += 1
        quantity = int(row.get("quantity") or 0)
        pieces += quantity
        width = float(row.get("width_mm") or 0)
        height = float(row.get("height_mm") or 0)
        area += width * height * quantity / 1_000_000
        thicknesses[round(float(row.get("thickness_mm") or 0), 1)] += quantity
    return {
        "panel_rows": panel_rows,
        "pieces": pieces,
        "area_m2": round(area, 3),
        "thicknesses": dict(thicknesses),
    }


def analyze_pdf(path: Path) -> dict[str, Any]:
    try:
        import pymupdf as fitz

        document = fitz.open(str(path))
        try:
            return {"pages": document.page_count, "encrypted": bool(document.needs_pass)}
        finally:
            document.close()
    except Exception as exc:  # noqa: BLE001
        return {"pages": 0, "error": f"{type(exc).__name__}"}


def analyze_image(path: Path) -> dict[str, Any]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            return {"width_px": image.width, "height_px": image.height}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}"}


def group_key(relative: str) -> str:
    """Группа = каталог проекта; ревизии не должны попасть в разные split."""
    parts = Path(relative).parts
    return parts[0] if parts else "root"


def split_groups(
    groups: Iterable[str],
    *,
    holdout_ratio: float = 0.2,
    seed: str = "furniture",
) -> dict[str, list[str]]:
    """Детерминированно разделить проекты на train/holdout.

    Ревизии и варианты одной работы уже сведены в одну группу (`group_key`),
    поэтому split не может «утечь» между train и holdout. Разделение по хэшу
    устойчиво: добавили новый проект — старые остались в своих частях.
    """
    unique = sorted({str(group) for group in groups})
    if not unique:
        return {"train": [], "holdout": []}
    ordered = sorted(
        unique,
        key=lambda group: hashlib.sha256(f"{seed}:{group}".encode()).hexdigest(),
    )
    holdout_count = max(1, round(len(ordered) * max(0.0, min(1.0, holdout_ratio))))
    holdout_count = min(holdout_count, len(ordered) - 1) if len(ordered) > 1 else 0
    holdout = ordered[:holdout_count]
    train = ordered[holdout_count:]
    return {"train": sorted(train), "holdout": sorted(holdout)}


def scan(root: Path, *, skip_xlsx: bool = False) -> list[FileInfo]:
    files: list[FileInfo] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(root))
        role = classify(path)
        extra: dict[str, Any] = {}
        if role == "manager_workbook" and not skip_xlsx:
            extra = analyze_workbook(path)
        elif role == "pro100_details":
            extra = analyze_details(path)
        elif role == "pdf_document":
            extra = analyze_pdf(path)
        elif role == "image" and path.stat().st_size < 30 * 1024 * 1024:
            extra = analyze_image(path)
        files.append(
            FileInfo(
                path=path,
                relative=relative,
                size=path.stat().st_size,
                mtime=datetime.fromtimestamp(path.stat().st_mtime).isoformat(
                    timespec="seconds"
                ),
                sha256=sha256_file(path),
                role=role,
                group=group_key(relative),
                extra=extra,
            )
        )
    return files


def build_manifest(files: list[FileInfo]) -> dict[str, Any]:
    """Приватный манифест: дедуп по содержимому и группировка ревизий."""
    duplicates: dict[str, list[str]] = defaultdict(list)
    for item in files:
        duplicates[item.sha256].append(item.relative)
    duplicate_groups = {
        digest: paths for digest, paths in duplicates.items() if len(paths) > 1
    }
    revision_groups: dict[str, list[str]] = defaultdict(list)
    for item in files:
        stem = re.sub(r"\s*\(\d+\)$", "", Path(item.relative).stem)
        stem = re.sub(r"[\s_-]*\d{6,8}$", "", stem)
        revision_groups[f"{item.group}/{stem}"].append(item.relative)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "root_files": len(files),
        "files": [item.as_dict() for item in files],
        "duplicates": duplicate_groups,
        "revision_groups": {
            key: paths for key, paths in revision_groups.items() if len(paths) > 1
        },
        "split": split_groups(item.group for item in files),
    }


def build_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    """Обезличенная сводка: без путей, имён файлов и клиентов."""
    files = manifest["files"]
    roles = Counter(item["role"] for item in files)
    sizes = Counter()
    for item in files:
        sizes[item["role"]] += item["size"]

    xlsx = [item for item in files if item["role"] == "manager_workbook" and item["extra"]]
    formula_cells = sum(item["extra"].get("formula_cells", 0) for item in xlsx)
    cached_cells = sum(item["extra"].get("cached_formula_cells", 0) for item in xlsx)
    uncached_cells = sum(item["extra"].get("uncached_formula_cells", 0) for item in xlsx)
    cost_blocks = sum(item["extra"].get("cost_block_sheets", 0) for item in xlsx)

    totals_present = sum(
        1 for item in xlsx if item["extra"].get("total_labels_found")
    )
    cost_price = sum(
        1 for item in xlsx if "себестоимость" in (item["extra"].get("totals") or {})
    )
    cash = sum(
        1 for item in xlsx if "налич" in (item["extra"].get("totals") or {})
    )
    noncash = sum(
        1 for item in xlsx if "безнал" in (item["extra"].get("totals") or {})
    )
    payment = sum(1 for item in xlsx if item["extra"].get("payment_method"))
    delivery = sum(1 for item in xlsx if item["extra"].get("delivery"))
    countertop = sum(1 for item in xlsx if item["extra"].get("countertop"))
    dates = sum(1 for item in xlsx if item["extra"].get("has_date_cells"))
    options = sum(item["extra"].get("option_rows", 0) for item in xlsx)
    external = sum(item["extra"].get("external_links", 0) for item in xlsx)
    read_errors = sum(1 for item in xlsx if item["extra"].get("read_error"))

    details = [item for item in files if item["role"] == "pro100_details"]
    panel_rows = sum(item["extra"].get("panel_rows", 0) for item in details)
    pieces = sum(item["extra"].get("pieces", 0) for item in details)
    area = round(sum(item["extra"].get("area_m2", 0.0) for item in details), 3)

    groups = {item["group"] for item in files}
    split = manifest.get("split") or {}
    duplicate_groups = manifest.get("duplicates") or {}
    revision_groups = manifest.get("revision_groups") or {}

    gaps = []
    if not details:
        gaps.append(
            "в датасете нет выгрузок details.txt — состав и площадь панелей "
            "сверять не с чем"
        )
    elif not any(item["role"] == "pro100_elements" for item in files):
        gaps.append("в выгрузках нет elements.txt — фурнитура не восстановима")
    if formula_cells and cached_cells < formula_cells:
        gaps.append(
            f"{formula_cells - cached_cells} формул без кэшированного значения — "
            "для чтения без Excel нужен пересчёт"
        )
    if xlsx and dates == 0:
        gaps.append("в расчётах нет дат — версию можно определить только по mtime")
    if xlsx and cost_price < len(xlsx):
        gaps.append(
            f"себестоимость найдена только в {cost_price} из {len(xlsx)} расчётов — "
            "сверка цены по остальным невозможна"
        )
    if xlsx and payment < len(xlsx):
        gaps.append(
            f"способ оплаты найден только в {payment} из {len(xlsx)} расчётов"
        )
    if xlsx and countertop < len(xlsx):
        gaps.append(
            f"столешница выделена только в {countertop} из {len(xlsx)} расчётов — "
            "в остальных цена может быть внутри строк материалов"
        )
    if not revision_groups:
        gaps.append("ревизий не найдено — сравнивать нечего")

    return {
        "generated_at": manifest.get("generated_at"),
        "files": {
            "total": len(files),
            "bytes": sum(item["size"] for item in files),
            "by_role": dict(sorted(roles.items())),
            "bytes_by_role": dict(sorted(sizes.items())),
        },
        "groups": {
            "count": len(groups),
            "duplicate_content_groups": len(duplicate_groups),
            "revision_groups": len(revision_groups),
            "train": len(split.get("train") or []),
            "holdout": len(split.get("holdout") or []),
        },
        "workbooks": {
            "count": len(xlsx),
            "read_errors": read_errors,
            "formula_cells": formula_cells,
            "cached_formula_cells": cached_cells,
            "uncached_formula_cells": uncached_cells,
            "cached_ratio": round(cached_cells / formula_cells, 4) if formula_cells else None,
            "cost_block_sheets": cost_blocks,
            "files_with_totals": totals_present,
            "files_with_cost_price": cost_price,
            "files_with_cash": cash,
            "files_with_noncash": noncash,
            "files_with_payment_method": payment,
            "files_with_delivery": delivery,
            "files_with_countertop": countertop,
            "files_with_date_cells": dates,
            "option_rows_heuristic": options,
            "external_links": external,
        },
        "details": {
            "files": len(details),
            "panel_rows": panel_rows,
            "pieces": pieces,
            "area_m2": area,
        },
        "gaps": gaps,
        "notes": [
            "Сводка обезличена: путей, имён файлов и клиентов нет.",
            "Приватный манифест с путями лежит в temp/ и в Git не коммитится.",
            (
                "Кромка по торцам и фурнитура в details.txt не выгружаются — "
                "точность по ним этим датасетом не измеряется."
            ),
        ],
    }


def collect(root: Path, *, skip_xlsx: bool = False) -> tuple[dict, dict]:
    files = scan(root, skip_xlsx=skip_xlsx)
    manifest = build_manifest(files)
    return manifest, build_summary(manifest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Инвентаризация эталонного датасета")
    parser.add_argument("--root", default="Olga_project", help="Каталог проектов")
    parser.add_argument("--out", default=str(DEFAULT_MANIFEST), help="Приватный манифест")
    parser.add_argument("--summary", default=str(DEFAULT_SUMMARY), help="Обезличенная сводка")
    parser.add_argument(
        "--skip-xlsx",
        action="store_true",
        help="Не читать xlsx (быстрее; формулы и блок стоимости не считаются)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = Path(args.root)
    if not root.is_dir():
        logger.error("Каталог не найден: %s", root)
        return 1
    manifest, summary = collect(root, skip_xlsx=args.skip_xlsx)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path = Path(args.summary)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(
        "Файлов: %s, групп: %s, сводка: %s",
        summary["files"]["total"],
        summary["groups"]["count"],
        summary_path,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
