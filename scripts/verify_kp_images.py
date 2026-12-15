"""Сверить изображения КП с конкретными комплектациями и ценами."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fitz
import numpy as np
from docx import Document
from PIL import Image

LIBRARY = ROOT / "docs/bazis/working_library"
ORDER_ID = "E2E-01"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _money(value: float) -> str:
    return f"{value:,.0f}".replace(",", " ")


def _collect_docx_text(document) -> str:
    parts = [paragraph.text for paragraph in document.paragraphs]

    def walk_tables(tables) -> None:
        for table in tables:
            for row in table.rows:
                for cell in row.cells:
                    parts.extend(
                        paragraph.text for paragraph in cell.paragraphs
                    )
                    walk_tables(cell.tables)

    walk_tables(document.tables)
    return "\n".join(parts)


def main() -> int:
    folder = LIBRARY / "orders" / ORDER_ID
    result = _load(folder / f"{ORDER_ID}_CLIENT_KP_RESULT.json")
    snapshot_id = str(result["snapshot_id"])
    pdf = fitz.open(LIBRARY / result["client_kp"]["pdf"])
    docx_path = LIBRARY / result["client_kp"]["docx"]
    document = Document(docx_path)
    doc_text = _collect_docx_text(document)
    doc_text_flat = "".join(doc_text.split())
    header_xml = document.sections[0].header._element.xml
    rows = []
    try:
        for index, config in enumerate(result["configurations"], start=1):
            name = config["name"]
            preview = LIBRARY / result["blender"]["previews"][config["tier"]]
            preview_image = np.asarray(
                Image.open(preview).convert("RGB")
            )
            page_index = next(
                page_index for page_index, page in enumerate(pdf)
                if f"Вариант {index}. {name}" in page.get_text()
            )
            page = pdf[page_index]
            page_text = page.get_text()
            page_text_flat = "".join(page_text.split())
            price = _money(float(config["final_cash"]))
            image_matches = []
            for image in page.get_images(full=True):
                data = pdf.extract_image(image[0])["image"]
                try:
                    candidate = np.asarray(
                        Image.open(__import__("io").BytesIO(data)).convert("RGB")
                    )
                except Exception:
                    continue
                if candidate.shape == preview_image.shape:
                    image_matches.append(bool(np.array_equal(
                        candidate, preview_image
                    )))
            # В DOCX проверить пиксельное соответствие сложнее; проверяем,
            # что страница/вариант/цена/ID/снимок присутствуют.
            doc_ok = (
                f"ВАРИАНТ {index}. {name.upper()}" in doc_text
                or f"Вариант {index}. {name}" in doc_text
            )
            rows.append({
                "tier": config["tier"],
                "name": name,
                "configuration_id": f"{ORDER_ID}:{config['tier']}",
                "snapshot_id": snapshot_id,
                "price": price,
                "preview": str(preview.relative_to(ROOT)),
                "preview_sha256": __import__("hashlib").sha256(
                    preview.read_bytes()
                ).hexdigest(),
                "pdf_page": page_index + 1,
                "pdf_image_matches_preview": bool(
                    image_matches and any(image_matches)
                ),
                "pdf_has_configuration_id": (
                    f"{ORDER_ID}:{config['tier']}" in page_text
                ),
                "pdf_has_snapshot_id": (
                    snapshot_id in page_text
                    or snapshot_id in page_text_flat
                ),
                "pdf_has_price": price in page_text,
                "docx_has_variant": doc_ok,
                "docx_has_price": (
                    price.replace(" ", "") in doc_text_flat
                ),
                "docx_has_configuration_id": (
                    f"{ORDER_ID}:{config['tier']}" in doc_text
                ),
                "docx_has_snapshot_id": snapshot_id in doc_text_flat,
                "docx_header_has_image": "graphic" in header_xml,
            })
    finally:
        pdf.close()
    report = {
        "order_id": ORDER_ID,
        "snapshot_id": snapshot_id,
        "pdf": result["client_kp"]["pdf"],
        "docx": result["client_kp"]["docx"],
        "rows": rows,
        "all_images_match": all(
            row["pdf_image_matches_preview"] for row in rows
        ),
        "all_prices_match": all(
            row["pdf_has_price"] and row["docx_has_price"]
            for row in rows
        ),
    }
    target = folder / "KP_IMAGE_MATCH_2026-12-16.json"
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
