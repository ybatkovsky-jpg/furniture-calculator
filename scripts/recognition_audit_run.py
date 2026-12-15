"""Прогон текущего распознавания по 10 страницам альбома.

Результат сохраняется без клиентских данных: только номера страниц,
модули, размеры, материалы и метаданные качества.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.image_analyzer import (
    UNIFIED_PROMPT_V2,
    GeminiImageAnalyzer,
)
from app.services.recognition_cache import module_to_dict, prompt_version

AUDIT_PAGES = (
    "0001", "0002", "0003", "0004", "0005",
    "0006", "0007", "0008", "0010", "0011",
)
DEFAULT_OUT = (
    ROOT / "docs" / "bazis" / "recognition"
    / "RECOGNITION_RUN_10_2026-12-15.json"
)


def _image_path(page: str) -> Path:
    matches = sorted(
        (ROOT / "input_images").glob(f"*page-{page}.jpg")
    )
    if not matches:
        raise FileNotFoundError(f"страница {page} не найдена")
    return matches[0]


async def run(pages: tuple[str, ...]) -> dict:
    analyzer = GeminiImageAnalyzer()
    rows = []
    try:
        for page in pages:
            image = _image_path(page)
            started = time.perf_counter()
            modules, zone, materials, confidence, meta = (
                await analyzer.analyze_page(image, return_meta=True)
            )
            elapsed = time.perf_counter() - started
            rows.append({
                "page": page,
                "image": image.name,
                "sha256": __import__("hashlib").sha256(
                    image.read_bytes()
                ).hexdigest(),
                "seconds": round(elapsed, 3),
                "zone": zone,
                "confidence": confidence,
                "materials": list(materials or []),
                "total_width_mm": meta.get("total_width_mm"),
                "door_count": meta.get("door_count"),
                "drawer_count": meta.get("drawer_count"),
                "meta": {
                    key: value for key, value in meta.items()
                    if key not in {"projection"}
                },
                "modules": [
                    module_to_dict(module) for module in modules
                ],
            })
            print(
                f"{page}: width={meta.get('total_width_mm')} "
                f"doors={meta.get('door_count')} "
                f"modules={len(modules)} {elapsed:.1f}s",
                flush=True,
            )
    finally:
        await analyzer.close()
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "prompt_version": prompt_version(UNIFIED_PROMPT_V2),
        "pages": len(rows),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", nargs="*", default=list(AUDIT_PAGES))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    report = asyncio.run(run(tuple(args.pages)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
