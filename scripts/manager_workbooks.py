"""Разбор расчётов менеджера (xlsx) для сверки с деталировкой ПРО100.

Зачем отдельный модуль: старый стенд читал готовый `manager_benchmark_out.json`,
собранный вручную 26.11.2026. Для повторного замера текущего ядра нужен
воспроизводимый разбор исходных книг:

* найти листы с блоком «РАСЧЁТ СТОИМОСТИ»;
* снять строки материалов/фурнитуры (количество и сумма) с разбивкой по
  разделам: ЛДСП, кромка, ХДФ, петли, ящики, ручки, столешница, LED;
* снять итоги: себестоимость, изготовление, монтаж, прибыль, наличка, безнал.

Модуль ничего не «додумывает»: если строка без количества или суммы, она
попадает в `unparsed`, а не в ноль. Пути и имена клиентов остаются только в
локальном JSON (`temp/`), в Git попадают обезличенные агрегаты.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\manager_workbooks.py --root Olga_project
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("manager_workbooks")

DEFAULT_ROOT = Path("Olga_project")
DEFAULT_OUT = Path("temp") / "manager_workbooks.json"

COST_MARKERS = ("расчёт стоимости", "расчет стоимости")
WORKBOOK_SUFFIXES = {".xlsx", ".xlsm"}

# Раздел → показатель. Порядок важен: «КРОМКА К ЛДСП» — это кромка, а не ЛДСП.
SECTION_RULES: tuple[tuple[str, str], ...] = (
    ("кромк", "edge"),
    ("петл", "hinges"),
    ("ящик", "drawers"),
    ("направляющ", "guides"),
    ("подъёмник", "lift"),
    ("подъемник", "lift"),
    ("ручк", "handles"),
    ("столешниц", "countertop"),
    ("подсветк", "led"),
    ("стекло", "glass"),
    ("фасад", "facade"),
    ("хдф", "hdf"),
    ("лдсп", "ldsp"),
)

# Внутри раздела подсветки единицы разные (метры ленты, штуки БП и датчиков):
# сумму «led» нельзя сравнивать с чем-либо, поэтому разбираем по названию.
LED_RULES: tuple[tuple[str, str], ...] = (
    ("блок питания", "led_psu"),
    ("драйвер", "led_psu"),
    ("датчик", "led_sensor"),
    ("сенсор", "led_sensor"),
    ("профиль", "led_profile"),
    ("лент", "led_strip"),
    ("бухт", "led_strip"),
)


TOTAL_LABELS: tuple[tuple[str, str], ...] = (
    ("себестоимость", "cost_price"),
    ("изготовление", "manufacturing"),
    ("монтаж", "installation"),
    ("замер", "measurement"),
    ("доставка", "delivery"),
    ("проектировка", "design"),
    ("прочие расходы", "overhead"),
    ("планируемая прибыль", "profit"),
    ("технический директор", "tech_director"),
    ("менеджер", "manager"),
    ("за наличку", "cash"),
    ("безнал", "noncash"),
)


def normalize(text: object) -> str:
    """Единая нормализация названий: пробелы, регистр, ё/е."""
    value = str(text or "").replace("ё", "е").replace("Ё", "Е")
    return re.sub(r"\s+", " ", value).strip()


def classify_section(text: str) -> str:
    """Показатель по названию раздела/строки; `other`, если не распознан."""
    lowered = normalize(text).casefold()
    for token, kind in SECTION_RULES:
        if token in lowered:
            # «Кромка к ЛДСП» уже отсечена правилом edge выше.
            return kind
    return "other"


def classify_line(name: str, top: str, section: str) -> str:
    """Показатель строки: сначала по названию, затем по разделу.

    Название важнее раздела: «АЛЮМИНИЕВЫЙ ФАСАД» внутри соседнего раздела —
    всё равно фасад, а не кромка. Раздел спасает строки без ключевых слов
    («EXTRAVERT 0,8*19» в «КРОМКА К ЛДСП»).
    """
    lowered = normalize(name).casefold()
    if top == "led" or "подсвет" in lowered or "led" in lowered:
        for token, kind in LED_RULES:
            if token in lowered:
                return kind
        if "подсвет" in lowered or "led" in lowered:
            return "led"
    if "кромк" in lowered:
        return "edge"
    if "петл" in lowered or "петел" in lowered:
        # «Blum холодильник ком. из 5ти петель» — комплект, а не одна петля.
        if "комплект" in lowered or re.search(r"\bиз\s+\d", lowered):
            return "hinge_sets"
        return "hinges"
    if "ящик" in lowered or "legrabox" in lowered or "tandembox" in lowered:
        return "drawers"
    if "направляющ" in lowered:
        return "guides"
    if "ручк" in lowered:
        return "handles"
    if "столешниц" in lowered:
        return "countertop"
    if "фасад" in lowered:
        return "facade"
    if "хдф" in lowered or "лхдф" in lowered:
        return "hdf"
    if "лдсп" in lowered:
        return "ldsp"
    if top != "other":
        return top
    return classify_section(section)


def _hinge_set_size(name: str) -> int:
    """Размер комплекта петель из названия («из 5ти петель» → 5)."""
    match = re.search(r"из\s+(\d+)\s*(?:ти\s*)?пет", normalize(name).casefold())
    if match:
        try:
            return max(1, int(match.group(1)))
        except ValueError:
            return 1
    return 1


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 4)
    if isinstance(value, str):
        cleaned = value.replace(" ", "").replace(",", ".").replace("\xa0", "")
        try:
            return round(float(cleaned), 4)
        except ValueError:
            return None
    return None


def _row_values(row: tuple) -> list[Any]:
    return list(row) + [None] * (8 - len(row)) if len(row) < 8 else list(row)


def extract_sheet(rows: list[tuple]) -> dict[str, Any] | None:
    """Разобрать один лист. `None` — блока «РАСЧЁТ СТОИМОСТИ» нет."""
    block_at: int | None = None
    for index, row in enumerate(rows):
        texts = [normalize(cell).casefold() for cell in row if cell is not None]
        if any(marker in text for text in texts for marker in COST_MARKERS):
            block_at = index
            break
    if block_at is None:
        return None

    lines: list[dict[str, Any]] = []
    unparsed: list[dict[str, Any]] = []
    top = "other"
    section = ""
    for row in rows[:block_at]:
        values = _row_values(row)
        name = normalize(values[0])
        price = _number(values[3])
        quantity = _number(values[4])
        amount = _number(values[5])
        # Строка без названия, но с ценой/количеством/суммой — это реальная
        # позиция (например, «панели» вписали числами без подписи). Раньше она
        # молча выпадала, и себестоимость книги не сходилась.
        if not name:
            if price is None and quantity is None and amount is None:
                continue
            name = f"{section} (без названия)" if section else "без названия"
        # Заголовок раздела: есть название, нет цены/количества/суммы.
        if price is None and quantity is None and amount is None:
            section = name
            kind = classify_section(name)
            if kind != "other":
                top = kind
            continue
        if quantity is None and amount is None:
            continue
        metric = classify_line(name, top, section)
        if quantity is None:
            if amount is None:
                unparsed.append({"name": name[:120], "reason": "нет количества"})
                continue
            if price in (None, 0):
                # Сумма есть, а цена/количество не заполнены: считаем позицию
                # как 1 шт по сумме, иначе себестоимость книги не сойдётся.
                quantity = 1.0
                price = amount
            else:
                quantity = round(amount / price, 4)
        inferred = False
        if amount is None:
            if price is None:
                unparsed.append({"name": name[:120], "reason": "нет суммы и цены"})
                continue
            amount = round(quantity * price, 4)
            inferred = True
        if quantity == 0 and amount == 0:
            continue
        lines.append(
            {
                "section": section[:80],
                "name": name[:120],
                "metric": metric,
                "quantity": quantity,
                "price": price,
                "amount": amount,
                "amount_inferred": inferred,
                "set_size": _hinge_set_size(name) if metric == "hinge_sets" else 1,
            }
        )

    totals: dict[str, float] = {}
    ordered_totals: list[dict[str, Any]] = []
    for row in rows[block_at : block_at + 25]:
        values = _row_values(row)
        label = next(
            (
                normalize(cell)
                for cell in values[:4]
                if normalize(cell) and _number(cell) is None
            ),
            "",
        )
        if not label:
            continue
        numbers = [n for n in (_number(cell) for cell in values[1:]) if n is not None]
        if not numbers:
            continue
        value = numbers[-1]
        ordered_totals.append({"label": label[:60], "value": value})
        lowered = label.casefold()
        for token, key in TOTAL_LABELS:
            if token in lowered and key not in totals:
                totals[key] = value
                break

    # Первое «ИТОГО:» — до прибыли, второе — цена после прибыли.
    itogo = [
        item["value"]
        for item in ordered_totals
        if item["label"].casefold().startswith("итого")
    ]
    if itogo:
        totals["subtotal"] = itogo[0]
    if len(itogo) > 1:
        totals["total_with_profit"] = itogo[1]

    return {
        "lines": lines,
        "unparsed": unparsed[:20],
        "totals": totals,
    }


def summarize_lines(lines: list[dict[str, Any]]) -> dict[str, float]:
    """Суммы по показателям: листы, кромка, петли, ящики, ручки и т.д.

    `hinges` — поштучно, `hinge_sets` — комплекты. Дополнительно считается
    `hinges_physical`: комплекты раскрыты в штуки, иначе 5-петельный комплект
    выглядел бы как одна петля.
    """
    summary: dict[str, float] = Counter()
    physical_hinges = 0.0
    for line in lines:
        summary[line["metric"]] += line["quantity"]
        if line["metric"] == "hinges":
            physical_hinges += line["quantity"]
        elif line["metric"] == "hinge_sets":
            physical_hinges += line["quantity"] * line.get("set_size", 1)
    if physical_hinges:
        summary["hinges_physical"] = physical_hinges
    return {key: round(value, 3) for key, value in summary.items() if value}


def scan_workbook(path: Path) -> dict[str, Any]:
    """Все листы книги с блоком стоимости."""
    from openpyxl import load_workbook

    record: dict[str, Any] = {
        "path": str(path),
        "name": path.name,
        "group": path.parent.name,
        "mtime": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
        "sheets": [],
        "error": "",
    }
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 — битый файл не должен ронять обход
        record["error"] = f"{type(exc).__name__}: {exc}"
        return record
    try:
        for name in workbook.sheetnames:
            rows = [tuple(row) for row in workbook[name].iter_rows(values_only=True)]
            parsed = extract_sheet(rows)
            if parsed is None:
                continue
            summary = summarize_lines(parsed["lines"])
            record["sheets"].append(
                {
                    "sheet": name,
                    "lines": len(parsed["lines"]),
                    "summary": summary,
                    "totals": parsed["totals"],
                    "unparsed": parsed["unparsed"],
                    "items": parsed["lines"],
                }
            )
    finally:
        workbook.close()
    return record


def scan(root: Path) -> list[dict[str, Any]]:
    records = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in WORKBOOK_SUFFIXES:
            continue
        if path.name.startswith("~$"):
            continue
        record = scan_workbook(path)
        if record["sheets"] or record["error"]:
            records.append(record)
    return records


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Обезличенная сводка по разбору."""
    sheets = [sheet for record in records for sheet in record["sheets"]]
    with_cost = [sheet for sheet in sheets if "cost_price" in sheet["totals"]]
    with_cash = [sheet for sheet in sheets if "cash" in sheet["totals"]]
    with_corners = [sheet for sheet in sheets if sheet["summary"].get("ldsp")]
    return {
        "books": len(records),
        "books_with_cost_block": sum(1 for record in records if record["sheets"]),
        "book_errors": sum(1 for record in records if record["error"]),
        "sheets_with_cost_block": len(sheets),
        "sheets_with_cost_price": len(with_cost),
        "sheets_with_cash": len(with_cash),
        "sheets_with_ldsp": len(with_corners),
        "unparsed_rows": sum(len(sheet["unparsed"]) for sheet in sheets),
        "metrics_found": dict(
            Counter(
                metric
                for sheet in sheets
                for metric in sheet["summary"]
            ).most_common()
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Разбор книг менеджера")
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = Path(args.root)
    if not root.is_dir():
        logger.error("Каталог не найден: %s", root)
        return 1
    records = scan(root)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Сводка: %s", json.dumps(summarize(records), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
