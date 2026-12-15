"""Замер прямого векторного извлечения из PDF без рендера всего листа."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_vector_pdf import extract_vector_page


def main() -> int:
    source = Path(
        "Olga_project/Виктор и Юлия ЖК Дежнев/"
        "Чертежи дизайн-проекта (обновленные) (1).pdf"
    )
    pages = [17, 18]
    rows = []
    for page_index in pages:
        data = extract_vector_page(source, page_index)
        rows.append({
            "page_number": page_index + 1,
            "line_count": data["line_count"],
            "rectangle_count": data["rectangle_count"],
            "horizontal_lines": data["horizontal_lines"],
            "vertical_lines": data["vertical_lines"],
            "curves": data["curves"],
            "text_spans": data["text_span_count"],
            "dimension_numbers": len(data["dimension_numbers"]),
            "dimension_chains": data["dimension_chains"],
        })
    output = {
        "source": str(source),
        "method": "PyMuPDF get_drawings() + get_text('dict'); без рендера",
        "pages": rows,
    }
    target = ROOT / "docs/bazis/recognition/VECTOR_PDF_PROBE_2026-12-16.json"
    target.write_text(
        json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(output, ensure_ascii=False, indent=1)[:5000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
