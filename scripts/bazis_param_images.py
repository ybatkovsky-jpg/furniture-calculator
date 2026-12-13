"""Схемы параметрических тумб для проверки технологом."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path("docs/bazis/parametric")
OUT = ROOT / "images"
OUT.mkdir(exist_ok=True)


def font(size: int) -> ImageFont.FreeTypeFont:
    for path in (r"C:\Windows\Fonts\DejaVuSans.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_variant(name: str, data: dict) -> None:
    p = data["parameters"]
    w, h, d = int(p["width"]), int(p["height"]), int(p["depth"])
    shelves, doors = int(p["shelves"]), int(p["doors"])
    img = Image.new("RGB", (1200, 760), "white")
    draw = ImageDraw.Draw(img)
    f = font(24)
    small = font(18)
    scale = min(620 / w, 560 / h)
    ox, oy = 80, 110
    fw, fh = w * scale, h * scale
    draw.rectangle((ox, oy, ox + fw, oy + fh), outline="black", width=3)
    for i in range(1, doors):
        x = ox + fw * i / doors
        draw.line((x, oy, x, oy + fh), fill="black", width=2)
    for i in range(1, shelves + 1):
        y = oy + fh * i / (shelves + 1)
        draw.line((ox, y, ox + fw, y), fill="gray", width=2)
    draw.text((ox, 40), f"{name}", fill="black", font=f)
    draw.text((ox, 72), f"front  W={w}  H={h}  doors={doors}  shelves={shelves}", fill="black", font=small)
    draw.text((ox, oy + fh + 20), f"W={w}", fill="black", font=small)
    draw.text((ox - 70, oy + fh / 2), f"H={h}", fill="black", font=small)
    sx = 820
    sw = d * (fh / h)
    draw.rectangle((sx, oy, sx + sw, oy + fh), outline="black", width=3)
    for i in range(1, shelves + 1):
        y = oy + fh * i / (shelves + 1)
        draw.line((sx + 8, y, sx + sw - 8, y), fill="gray", width=2)
    draw.text((sx, 72), f"side  D={d}  H={h}", fill="black", font=small)
    draw.text((sx, oy + fh + 20), f"D={d}", fill="black", font=small)
    draw.text((40, 720), "Схема по параметрам, не CAD-скриншот. Проверять размеры и состав.", fill="black", font=small)
    img.save(OUT / f"{name}.png")


def main() -> int:
    for path in sorted(ROOT.glob("*.json")):
        if path.name.endswith("_BOM.json") or path.name == "BOM_SUMMARY.json":
            continue
        draw_variant(path.stem, json.loads(path.read_text(encoding="utf-8")))
    print("images", len(list(OUT.glob("*.png"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
