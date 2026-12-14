"""Восстановление недостающих характеристик материалов на КОПИИ БД.

Источники (каждый факт пишется в таблицу ``price_characteristic_evidence``):

* действующие прайсы/шаблон ``templates/Таблица для расчетов пустая.xlsx``
  (толщина и формат в наименовании);
* собственные наименования позиций прайса (``EVOGLOSS 16мм``,
  ``SLOTEX 3000*1200``, ``Столешница постформинг 38мм``);
* подтверждённый реестр форматов ``app/domain/catalog.py::SHEET_FORMATS``;
* предыдущие проекты PRO100 (``docs/pro100_reports/**/details.txt``):
  ``ЛДСП\\Egger\\16 мм\\...``;
* бланки заказов ``Olga_project`` (``ЛДСП 16 мм ... Ламарти``).

Рабочая БД не изменяется: скрипт копирует её в ``--target-db`` и работает
только с копией. Заполняются только пустые поля; уже заполненные значения
не перезаписываются. Если источник даёт разные значения для одного поля,
поле остаётся пустым (конфликт виден в отчёте).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MATERIAL_CATEGORIES = {
    "ЛДСП", "Фасады", "МДФ", "МДФ плиты", "ЭФТРИ ПВХ",
    "Столешницы", "ХДФ", "Алюминиевый фасад", "Лакокраска",
}

BRAND_ALIASES = {
    "egger": "EGGER",
    "ламарти": "LAMARTY",
    "lamarty": "LAMARTY",
    "extravert": "EXTRAVERT",
    "slotex": "SLOTEX",
    "томлесдрев": "ТОМЛЕСДРЕВ",
    "томлес": "ТОМЛЕСДРЕВ",
    "emdiway": "EMDIWAY",
    "agt": "AGT",
    "evogloss": "EVOGLOSS",
    "evosoft": "EVOSOFT",
    "eterno": "ETERNO",
}

FORMAT_RE = re.compile(r"(\d{3,4})\s*[*xх×]\s*(\d{3,4})(?:\s*[*xх×]\s*(\d{1,2}))?")
THICKNESS_RE = re.compile(
    r"(?<!\d)(\d{1,2}(?:[.,]\d+)?(?:\s*[/xх]\s*\d{1,2}(?:[.,]\d+)?)?)\s*мм",
    re.IGNORECASE,
)
PRO100_LDSP_RE = re.compile(r"ЛДСП\\([^\\]+)\\([^\\]+)", re.IGNORECASE)


@dataclass(frozen=True)
class Evidence:
    field: str
    value: object
    source_type: str
    source_ref: str
    detail: str


def normalize(value: object) -> str:
    text = str(value or "").lower().replace("ё", "е")
    text = text.replace("\\r", " ").replace("\\n", " ")
    return " ".join(re.sub(r"[^0-9a-zа-я]+", " ", text).split())


def parse_thickness(text: str) -> tuple[float, ...]:
    match = THICKNESS_RE.search(text or "")
    if not match:
        return ()
    return tuple(float(part.replace(",", ".")) for part in re.split(r"\s*[/xх]\s*", match.group(1)))


def parse_format(text: str) -> tuple[int, int, float | None] | None:
    match = FORMAT_RE.search(text or "")
    if not match:
        return None
    first, second, third = match.groups()
    dims = sorted((int(first), int(second)), reverse=True)
    return dims[0], dims[1], float(third) if third else None


def infer_brand(item: dict) -> str | None:
    brand = str(item.get("brand") or "").strip()
    if brand:
        return BRAND_ALIASES.get(brand.casefold(), brand.upper())
    text = normalize(item.get("name"))
    for alias, canonical in BRAND_ALIASES.items():
        if alias in text:
            return canonical
    return None


def pro100_thickness_evidence(pro100_dir: Path) -> dict[str, dict]:
    """Бренд → {thickness: {...}} по previous-project выгрузкам PRO100."""
    counts: dict[tuple[str, float], int] = Counter()
    refs: dict[tuple[str, float], list[str]] = defaultdict(list)
    for path in sorted(pro100_dir.rglob("*.txt")):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in PRO100_LDSP_RE.finditer(text):
            brand_text, rest = match.group(1), match.group(2)
            brand = BRAND_ALIASES.get(brand_text.strip().casefold())
            if brand is None:
                continue
            thickness_match = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*мм", rest)
            if not thickness_match:
                continue
            thickness = float(thickness_match.group(1).replace(",", "."))
            key = (brand, thickness)
            counts[key] += 1
            ref = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
            if ref not in refs[key]:
                refs[key].append(ref)
    result: dict[str, dict] = defaultdict(dict)
    for (brand, thickness), count in counts.items():
        result[brand][thickness] = {
            "count": count,
            "refs": refs[(brand, thickness)][:3],
            "example": "",
        }
    return {brand: values for brand, values in result.items()}


def olga_blank_thickness_evidence(root: Path) -> dict[str, dict]:
    """Бланки заказов: строка «ЛДСП 16 мм ... Ламарти»."""
    result: dict[str, dict] = defaultdict(dict)
    try:
        import openpyxl
    except ImportError:  # pragma: no cover
        return result
    pattern = re.compile(r"ЛДСП\s*(\d{1,2}(?:[.,]\d+)?)\s*мм\s*(.+)", re.IGNORECASE)
    for path in sorted((root / "Olga_project").rglob("*.xlsx")):
        try:
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:  # noqa: BLE001, S112
            continue
        try:
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    for cell in row:
                        if not isinstance(cell, str):
                            continue
                        match = pattern.search(cell.replace("\n", " "))
                        if not match:
                            continue
                        thickness = float(match.group(1).replace(",", "."))
                        tail = normalize(match.group(2))
                        for alias, brand in BRAND_ALIASES.items():
                            if alias in tail:
                                result[brand][thickness] = {
                                    "count": 1,
                                    "refs": [
                                        str(path.relative_to(ROOT))
                                        if path.is_relative_to(ROOT) else str(path)
                                    ],
                                    "example": cell.strip(),
                                }
        finally:
            workbook.close()
    return {brand: values for brand, values in result.items()}


def workbook_evidence(path: Path) -> list[dict]:
    """Строки прайса-шаблона с толщиной/форматом в наименовании."""
    try:
        import openpyxl
    except ImportError:  # pragma: no cover
        return []
    if not path.exists():
        return []
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    result = []
    try:
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                for cell in row:
                    if not isinstance(cell, str) or len(cell.strip()) < 4:
                        continue
                    thickness = parse_thickness(cell)
                    fmt = parse_format(cell)
                    if not thickness and not fmt:
                        continue
                    result.append({
                        "name": normalize(cell),
                        "raw": cell.strip().replace("\n", " "),
                        "thickness": max(thickness) if thickness else None,
                        "format": (fmt[0], fmt[1]) if fmt else None,
                        "format_thickness": fmt[2] if fmt else None,
                        "sheet": sheet.title,
                    })
    finally:
        workbook.close()
    return result


def collect_evidence(item: dict, pro100: dict, olga: dict, workbook: list[dict]) -> list[Evidence]:
    """Все кандидаты на заполнение одного поля позиции прайса."""
    name = str(item.get("name") or "")
    category = str(item.get("category") or "")
    brand = infer_brand(item)
    evidence: list[Evidence] = []
    if category not in MATERIAL_CATEGORIES:
        return evidence
    thicknesses = parse_thickness(name)
    fmt = parse_format(name)
    if thicknesses:
        evidence.append(Evidence(
            "thickness_mm", max(thicknesses), "price_item_name",
            f"price_items.id={item.get('id')}",
            f"наименование: {name.replace(chr(10), ' ')[:200]}",
        ))
    if fmt:
        evidence.append(Evidence(
            "sheet_width_mm", fmt[0], "price_item_name",
            f"price_items.id={item.get('id')}", "размеры в наименовании",
        ))
        evidence.append(Evidence(
            "sheet_height_mm", fmt[1], "price_item_name",
            f"price_items.id={item.get('id')}", "размеры в наименовании",
        ))
        if fmt[2] is not None:
            evidence.append(Evidence(
                "thickness_mm", fmt[2], "price_item_name",
                f"price_items.id={item.get('id')}",
                "третье число в наименовании (стеновая панель)",
            ))

    if category in ("ЛДСП", "МДФ", "МДФ плиты") and brand:
        # Формат из подтверждённого реестра (только листовые позиции).
        if (str(item.get("price_unit") or "") == "лист" and category == "ЛДСП"
                and not fmt):
            from app.domain.catalog import SHEET_FORMATS

            if brand.upper() in SHEET_FORMATS:
                width, height = SHEET_FORMATS[brand.upper()]
                big, small = max(width, height), min(width, height)
                evidence.append(Evidence(
                    "sheet_width_mm", big, "confirmed_sheet_format_registry",
                    "app/domain/catalog.py::SHEET_FORMATS",
                    f"подтверждённый формат бренда {brand}",
                ))
                evidence.append(Evidence(
                    "sheet_height_mm", small, "confirmed_sheet_format_registry",
                    "app/domain/catalog.py::SHEET_FORMATS",
                    f"подтверждённый формат бренда {brand}",
                ))
        # Толщина из предыдущих проектов: только если бренд однозначен.
        projected = {**pro100.get(brand, {}), **olga.get(brand, {})}
        if (len(projected) == 1 and not thicknesses
                and not (fmt and fmt[2] is not None)):
            thickness, meta = next(iter(projected.items()))
            evidence.append(Evidence(
                "thickness_mm", thickness,
                "previous_project_pro100" if brand in pro100 and thickness in pro100[brand]
                else "previous_project_olga",
                ", ".join(meta.get("refs") or []) or "previous project",
                meta.get("example") or f"толщина {thickness:g} мм в предыдущем проекте",
            ))

    # Толщина/формат из прайс-шаблона: сопоставляем значимые токены.
    item_tokens = {token for token in normalize(name).split() if len(token) >= 4}
    candidates = []
    # Для ЛДСП толщина/формат берутся из имени позиции, реестра форматов и
    # предыдущих проектов; общий прайс-шаблон не содержит толщину ЛДСП и
    # даёт ложные совпадения по слову «EGGER» с чужими строками.
    template_rows = workbook if category != "ЛДСП" else []
    for row in template_rows:
        row_tokens = {token for token in row["name"].split() if len(token) >= 4}
        if not item_tokens or not row_tokens:
            continue
        common = item_tokens & row_tokens
        if common:
            candidates.append((len(common), row))
    if candidates:
        candidates.sort(key=lambda pair: -pair[0])
        best_score = candidates[0][0]
        best = [row for score, row in candidates if score == best_score]
        thickness_values = {row["thickness"] for row in best if row["thickness"] is not None}
        if len(thickness_values) == 1 and not thicknesses:
            evidence.append(Evidence(
                "thickness_mm", next(iter(thickness_values)), "price_template",
                "templates/Таблица для расчетов пустая.xlsx",
                f"шаблон прайса: {best[0]['raw'][:160]}",
            ))
        format_values = {row["format"] for row in best if row["format"] is not None}
        if len(format_values) == 1 and not fmt:
            width, height = next(iter(format_values))
            evidence.append(Evidence(
                "sheet_width_mm", width, "price_template",
                "templates/Таблица для расчетов пустая.xlsx",
                f"шаблон прайса: {best[0]['raw'][:160]}",
            ))
            evidence.append(Evidence(
                "sheet_height_mm", height, "price_template",
                "templates/Таблица для расчетов пустая.xlsx",
                f"шаблон прайса: {best[0]['raw'][:160]}",
            ))
    return evidence


def choose_value(evidence: list[Evidence], field: str) -> Evidence | None:
    values = {item.value for item in evidence if item.field == field}
    if len(values) != 1:
        return None
    return next(item for item in evidence if item.field == field)


def unresolved_alternatives(item: dict, pro100: dict, olga: dict) -> list[dict]:
    """Поля, где источники дают разные значения и автоматический выбор запрещён."""
    brand = infer_brand(item)
    category = str(item.get("category") or "")
    if not brand or category not in ("ЛДСП", "МДФ", "МДФ плиты"):
        return []
    projected = {**pro100.get(brand, {}), **olga.get(brand, {})}
    if len(projected) <= 1:
        return []
    refs = []
    for meta in projected.values():
        for ref in meta.get("refs") or []:
            if ref not in refs:
                refs.append(ref)
    return [{
        "field": "thickness_mm",
        "values": sorted(projected),
        "source_refs": refs[:5],
        "reason": (
            f"предыдущие проекты содержат разные толщины бренда {brand}: "
            + ", ".join(f"{value:g} мм" for value in sorted(projected))
        ),
    }]


def ensure_evidence_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS price_characteristic_evidence (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            price_item_id INTEGER NOT NULL,
            article TEXT,
            field TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_ref TEXT,
            detail TEXT,
            applied_at TEXT NOT NULL
        )
        """
    )


def apply_backfill(source_db: Path, target_db: Path, *, pro100_dir: Path,
                   olga_root: Path, template_xlsx: Path) -> dict:
    source_db = source_db.resolve()
    target_db = target_db.resolve()
    if source_db == target_db:
        raise ValueError("нельзя изменять рабочую БД: target-db должна быть копией")
    if not target_db.exists():
        target_db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_db, target_db)
    pro100 = pro100_thickness_evidence(pro100_dir)
    olga = olga_blank_thickness_evidence(olga_root)
    workbook = workbook_evidence(template_xlsx)

    connection = sqlite3.connect(target_db)
    connection.row_factory = sqlite3.Row
    try:
        ensure_evidence_table(connection)
        rows = [dict(row) for row in connection.execute(
            "select * from price_items where is_active=1 order by id"
        )]
        changes = []
        conflicts = []
        unresolved = []
        now = datetime.now(UTC).isoformat(timespec="seconds")
        for item in rows:
            evidence = collect_evidence(item, pro100, olga, workbook)
            for field in ("thickness_mm", "sheet_width_mm", "sheet_height_mm"):
                if item.get(field) is not None:
                    continue
                options = [entry for entry in evidence if entry.field == field]
                values = {entry.value for entry in options}
                if not options:
                    for alternative in unresolved_alternatives(item, pro100, olga):
                        if alternative["field"] == field:
                            unresolved.append({
                                "price_item_id": item["id"],
                                "name": item.get("name"),
                                "article": item.get("sku") or item.get("internal_id"),
                                **alternative,
                            })
                    continue
                if len(values) != 1:
                    conflicts.append({
                        "price_item_id": item["id"], "article": item.get("internal_id"),
                        "field": field, "values": sorted(map(str, values)),
                        "source": "несколько источников",
                    })
                    continue
                chosen = choose_value(options, field)
                if chosen is None:
                    continue
                connection.execute(
                    f"update price_items set {field}=? where id=? and {field} is null",
                    (chosen.value, item["id"]),
                )
                connection.execute(
                    "insert into price_characteristic_evidence "
                    "(price_item_id, article, field, old_value, new_value, source_type, "
                    "source_ref, detail, applied_at) values (?,?,?,?,?,?,?,?,?)",
                    (item["id"], item.get("sku") or item.get("internal_id"), field,
                     None, str(chosen.value), chosen.source_type,
                     chosen.source_ref, chosen.detail, now),
                )
                changes.append({
                    "price_item_id": item["id"],
                    "name": item.get("name"),
                    "article": item.get("sku") or item.get("internal_id"),
                    "field": field,
                    "new_value": chosen.value,
                    "source_type": chosen.source_type,
                    "source_ref": chosen.source_ref,
                    "detail": chosen.detail,
                })
        connection.commit()
        return {
            "target_db": str(target_db),
            "changes": changes,
            "conflicts": conflicts,
            "unresolved": unresolved,
            "changed_fields": len(changes),
            "changed_items": len({row["price_item_id"] for row in changes}),
            "by_field": dict(Counter(row["field"] for row in changes)),
            "by_source": dict(Counter(row["source_type"] for row in changes)),
        }
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-db", type=Path,
                        default=ROOT / "data" / "furniture.db")
    parser.add_argument("--target-db", type=Path, required=True)
    parser.add_argument("--pro100-dir", type=Path,
                        default=ROOT / "docs" / "pro100_reports")
    parser.add_argument("--olga-root", type=Path, default=ROOT)
    parser.add_argument("--template-xlsx", type=Path,
                        default=ROOT / "templates" / "Таблица для расчетов пустая.xlsx")
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    result = apply_backfill(
        args.source_db, args.target_db,
        pro100_dir=args.pro100_dir, olga_root=args.olga_root,
        template_xlsx=args.template_xlsx,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "changed_fields": result["changed_fields"],
        "changed_items": result["changed_items"],
        "by_field": result["by_field"],
        "by_source": result["by_source"],
        "conflicts": len(result["conflicts"]),
        "unresolved": len(result["unresolved"]),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
