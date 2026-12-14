"""Извлечь цены/единицы/характеристики из прошлых смет и КП REAL-KITCHEN-02."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SOURCE = Path(
    r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02\source"
)
OUT_DIR = ROOT / "docs" / "bazis" / "real_kitchen_02"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def _unit(section: str, name: str) -> tuple[str, str]:
    text = f"{section} {name}".casefold()
    if "кромка" in text or "обточка" in text:
        return "м", "название/раздел: кромка или обточка"
    if "стекло" in text or "зеркал" in text:
        if "изготовление" in text or " шт" in text:
            return "шт", "название: изготовление детали"
        return "м²", "раздел стекла"
    if "лакокраска" in section.casefold() or "эмаль" in text:
        return "м²", "раздел лакокраски"
    if "ivego" in section.casefold() or "плёнка" in text or "пленка" in text:
        return "м²", "раздел IVEGO/плёнка"
    if any(token in text for token in (
        "evogloss", "evosoft", "emdiway", "agt", "мдф", "лмдф",
    )) and "кромка" not in text and "фасад" not in text:
        return "лист", "название/раздел: МДФ-плита (лист)"
    if "лдсп" in section.casefold() or "хдф" in section.casefold():
        return "лист", "раздел листового материала"
    if "мдф" in section.casefold() and "фасад" not in text:
        return "лист", "раздел МДФ-плит"
    if "gola" in text or "профиль" in text or "цокол" in text:
        return "шт", "название: профиль/цоколь комплектом"
    if "подсветка" in section.casefold() or "блок питания" in text \
            or "датчик" in text or "профиль для подсветки" in text:
        return "шт", "раздел подсветки"
    if "ручк" in text:
        return "шт", "название: ручка"
    if any(token in text for token in (
        "петл", "ящик", "направ", "подъемник", "сушк", "корзин",
        "бутылочниц", "лоток", "поддон", "комплект", "уголок",
    )):
        return "шт", "раздел фурнитуры"
    return "шт", "единица не указана в книге; принята по умолчанию для позиции"


def _read_workbook(path: Path) -> dict:
    from openpyxl import load_workbook

    workbook = load_workbook(path, data_only=True, read_only=True)
    sheets = []
    for worksheet in workbook.worksheets:
        section = ""
        rows = []
        for index, row in enumerate(worksheet.iter_rows(values_only=True), 1):
            if not row:
                continue
            name = str(row[0]).strip() if row[0] is not None else ""
            price = _num(row[3]) if len(row) > 3 else None
            quantity = _num(row[4]) if len(row) > 4 else None
            planned = _num(row[5]) if len(row) > 5 else None
            if (
                name and price is None and quantity is None
                and len([cell for cell in row if cell not in (None, "")]) <= 3
            ):
                # Заголовок раздела: нет цены/количества.
                section = name
                continue
            if price is None and quantity in (None, 0):
                continue
            unit, unit_basis = _unit(section, name)
            rows.append({
                "row": index,
                "section": section,
                "name": name,
                "color": row[1] if len(row) > 1 else None,
                "supplier": row[2] if len(row) > 2 else None,
                "price": price,
                "quantity": quantity,
                "planned": planned,
                "unit": unit,
                "unit_basis": unit_basis,
                "selected_in_project": bool(quantity and quantity > 0),
            })
        sheets.append({"sheet": worksheet.title, "rows": rows})
    return {"file": path.name, "sha256": _sha(path), "sheets": sheets}


def _read_kp(path: Path) -> dict:
    from docx import Document

    document = Document(path)
    tables = []
    for table in document.tables:
        rows = [
            [cell.text.strip() for cell in row.cells]
            for row in table.rows
        ]
        tables.append(rows)
    paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    return {
        "file": path.name,
        "sha256": _sha(path),
        "paragraphs": paragraphs,
        "tables": tables,
    }


def main() -> int:
    workbooks = [
        _read_workbook(SOURCE / "Расчет кухни с корректировками 29.06.xlsx"),
        _read_workbook(SOURCE / "кухня бюджетный.xlsx"),
    ]
    kp = _read_kp(SOURCE / "коммерческое предложение по мебели от 29.06.docx")
    payload = {
        "schema_version": "real-kitchen-02-source-price-evidence-1.0",
        "project": "REAL-KITCHEN-02",
        "note": (
            "Извлечённые исторические цены/единицы/характеристики проектов "
            "не подменяют действующий прайс и не используются для подгонки "
            "финансовых коэффициентов."
        ),
        "commercial_offer": kp,
        "workbooks": workbooks,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / "SOURCE_PRICE_EVIDENCE_2026-12-15.json"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    selected = []
    for book in workbooks:
        for sheet in book["sheets"]:
            for row in sheet["rows"]:
                if row["selected_in_project"] and row["price"] is not None:
                    selected.append({
                        "file": book["file"], "sheet": sheet["sheet"],
                        "row": row["row"], "name": row["name"],
                        "price": row["price"], "quantity": row["quantity"],
                        "unit": row["unit"], "unit_basis": row["unit_basis"],
                        "supplier": row["supplier"],
                    })
    md = [
        "# REAL-KITCHEN-02: извлечённые цены из прошлых смет и КП",
        "",
        (
            "Источник: локальные файлы проектной папки (не в Git). "
            "Цены ниже — исторические доказательства, не замена действующему "
            "прайсу и не основание для подгонки коэффициентов."
        ),
        "",
        "## Материалы из КП 29.06",
        "",
    ]
    for table in kp["tables"][:1]:
        for row in table:
            if row and any(cell for cell in row):
                md.append("- " + " ".join(cell for cell in row if cell))
    md += [
        "",
        "## Строки прошлых смет с количеством и ценой",
        "",
        "| Файл | Лист | Строка | Позиция | Цена | Кол-во | Ед. |",
        "|---|---|---:|---|---:|---:|---|",
    ]
    for row in selected:
        md.append(
            f"| {row['file']} | {row['sheet']} | {row['row']} | "
            f"{row['name']} | {row['price']} | {row['quantity']} | "
            f"{row['unit']} |"
        )
    md += [
        "",
        (
            f"Всего извлечено выбранных строк: **{len(selected)}**; "
            f"JSON: `{json_path.name}`."
        ),
        "",
    ]
    md_path = OUT_DIR / "SOURCE_PRICE_EVIDENCE_2026-12-15.md"
    md_path.write_text("\n".join(md), encoding="utf-8")
    print(json.dumps({
        "json": str(json_path), "md": str(md_path),
        "selected_lines": len(selected),
        "workbooks": [book["file"] for book in workbooks],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
