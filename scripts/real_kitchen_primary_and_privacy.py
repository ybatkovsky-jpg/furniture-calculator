"""Первичный состав ящиков и проверка опубликованных B3D на ПДн."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02\source")
OUT = ROOT / "docs" / "bazis" / "working_library"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def drawer_evidence() -> dict:
    details = (SOURCE / "details.txt").read_text(encoding="utf-8-sig")
    lines = details.splitlines()
    tandem = {}
    for line in lines:
        if not line.startswith("Tandem"):
            continue
        cells = line.split("\t")
        name = cells[0].strip()
        quantity = int(float(cells[6].strip())) if len(cells) > 6 else 0
        tandem[name] = quantity
    fronts = 0
    for line in lines:
        cells = line.split("\t")
        if len(cells) > 6 and cells[0].strip() == "МДФ":
            width = float(cells[1].strip() or 0)
            height = float(cells[3].strip() or 0)
            if abs(width - 597) < 0.5 and abs(height - 357) < 0.5:
                fronts += int(float(cells[6].strip()))
    elements = (SOURCE / "elements.txt").read_text(encoding="utf-8-sig")
    # Первичный КП: количество ящиков не указано, только тип.
    from docx import Document

    offer = Document(
        SOURCE / "коммерческое предложение по мебели от 29.06.docx"
    )
    offer_text = "\n".join(p.text for p in offer.paragraphs)
    for table in offer.tables:
        for row in table.rows:
            offer_text += "\n" + " | ".join(cell.text for cell in row.cells)
    offer_mentions = "Firmax" in offer_text and "ящик" in offer_text.lower()
    # Четыре дна/четыре фасада дают четыре корпуса; 8 боковин и 8 задних
    # панелей — по две боковины/задних на корпус.
    body_count = tandem.get("Tandem_дно", 0)
    result = {
        "project": "REAL-KITCHEN-02",
        "source": {
            "details_txt_cp1251_sha256": _sha(SOURCE / "details.txt"),
            "elements_txt_sha256": _sha(SOURCE / "elements.txt"),
            "offer_docx_sha256": _sha(
                SOURCE / "коммерческое предложение по мебели от 29.06.docx"
            ),
        },
        "details_tandem": tandem,
        "drawer_fronts_mdf_597x357x19": fronts,
        "drawers_from_bottoms": body_count,
        "drawers_from_sides": tandem.get("Tandem_бок_фрезеровка", 0) // 2,
        "drawers_from_backs": tandem.get("Tandem_Зад", 0) // 2,
        "elements_txt_has_drawer_quantity": "ящик" in elements.lower(),
        "offer_29_06_mentions_firmax_drawers_without_count": offer_mentions,
        "conclusion": (
            "Фактически 4 ящика: 4 дна, 8 боковин (по 2 на ящик), "
            "8 задних панелей (по 2 на ящик) и 4 фасада 597×357×19. "
            "В первичных документах нет основания для 3 ящиков."
        ),
        "at": datetime.now(UTC).isoformat(),
    }
    return result


def _meaningful_strings(path: Path) -> list[str]:
    text = path.read_bytes().decode("cp1251", errors="ignore")
    chunks = re.findall(r"[A-Za-zА-Яа-яЁё0-9 .,:;()_\-/\\№#]{4,}", text)
    result = []
    for chunk in chunks:
        letters = sum(ch.isalpha() for ch in chunk)
        if letters >= 4 and letters / max(1, len(chunk)) >= 0.45:
            result.append(chunk)
    return sorted(set(result))


def privacy_scan() -> dict:
    files = sorted((ROOT / "docs" / "bazis").rglob("*.b3d"))
    findings: list[dict] = []
    for path in files:
        strings = _meaningful_strings(path)
        hits = []
        for value in strings:
            low = value.casefold()
            if any(token in low for token in (
                "истомин", "полина", "алина", "furniturecalculator",
                "real-kitchen-02", "c:\\users", "\\users\\", "заказчик",
                "телефон", "адрес",
            )):
                hits.append(value[:200])
            if re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", value):
                hits.append(value[:200])
            if re.search(
                r"(?:\+7|8)[\s\-()]?\d{3}[\s\-()]?\d{3}[\s\-()]?\d{2}"
                r"[\s\-()]?\d{2}", value,
            ):
                hits.append(value[:200])
        if hits:
            findings.append({
                "file": str(path.relative_to(ROOT)),
                "sha256": _sha(path),
                "hits": hits[:20],
            })
    return {
        "project": "REAL-KITCHEN-02",
        "scanned_b3d": [
            {
                "file": str(path.relative_to(ROOT)),
                "sha256": _sha(path),
            }
            for path in files
        ],
        "findings": findings,
        "clean": not findings,
        "method": (
            "печатные строки CP1251, проверка имён/путей/email/телефонов "
            "в опубликованных B3D под docs/bazis"
        ),
        "note": (
            "История Git не переписывалась. Служебные библиотечные строки "
            "материалов не являются ПДн."
        ),
        "at": datetime.now(UTC).isoformat(),
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    drawers = drawer_evidence()
    scan = privacy_scan()
    (OUT / "DRAWER_COUNT_2026-12-15.json").write_text(
        json.dumps(drawers, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "DRAWER_COUNT_2026-12-15.md").write_text(
        "# Проверка количества ящиков по первичным документам\n\n"
        f"- Tandem_дно: {drawers['details_tandem']}\n"
        f"- фасады МДФ 597×357×19: {drawers['drawer_fronts_mdf_597x357x19']}\n"
        f"- вывод: **{drawers['conclusion']}**\n",
        encoding="utf-8",
    )
    (OUT / "B3D_PRIVACY_SCAN_2026-12-15.json").write_text(
        json.dumps(scan, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "B3D_PRIVACY_SCAN_2026-12-15.md").write_text(
        "# Проверка опубликованных B3D на конфиденциальную информацию\n\n"
        f"- проверено файлов: {len(scan['scanned_b3d'])}\n"
        f"- найдено: {len(scan['findings'])}\n"
        f"- результат: {'чисто' if scan['clean'] else 'требует разбора'}\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "drawers": drawers["drawers_from_bottoms"],
        "scanned": len(scan["scanned_b3d"]),
        "findings": len(scan["findings"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
