"""3D-схемы и вид без фасадов для технолога."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path("docs/bazis/parametric")
OUT = ROOT / "images"
OUT.mkdir(exist_ok=True)


def font(size: int):
    for path in (r"C:\Windows\Fonts\DejaVuSans.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw(name: str, data: dict) -> None:
    p = data["parameters"]
    w, h, d = int(p["width"]), int(p["height"]), int(p["depth"])
    shelves, doors = int(p["shelves"]), int(p["doors"])
    # 3D isometric
    img = Image.new("RGB", (1100, 800), "white")
    dr = ImageDraw.Draw(img)
    f, small = font(24), font(17)
    ox, oy = 180, 170
    s = min(560 / w, 520 / h)
    fw, fh = w * s, h * s
    dx, dy = d * s * 0.55, -d * s * 0.38
    front = [(ox, oy), (ox + fw, oy), (ox + fw, oy + fh), (ox, oy + fh)]
    back = [(x + dx, y + dy) for x, y in front]
    for a, b in zip(front, back):
        dr.line((*a, *b), fill="black", width=3)
    dr.polygon(front, outline="black")
    dr.polygon(back, outline="black")
    for i in range(1, shelves + 1):
        y = oy + fh * i / (shelves + 1)
        dr.line((ox, y, ox + fw, y), fill="gray", width=2)
    for i in range(1, doors):
        x = ox + fw * i / doors
        dr.line((x, oy, x, oy + fh), fill="black", width=2)
    dr.text((ox, 50), f"{name}: 3D-схема", fill="black", font=f)
    dr.text((ox, 85), f"W={w} H={h} D={d}; shelves={shelves}; doors={doors}", fill="black", font=small)
    dr.text((40, 750), "Геометрическая схема по спецификации, не CAD-рендер.", fill="black", font=small)
    img.save(OUT / f"{name}_3d.png")

    # front without facades
    img = Image.new("RGB", (900, 800), "white")
    dr = ImageDraw.Draw(img)
    ox, oy = 100, 130
    s = min(650 / w, 560 / h)
    fw, fh = w * s, h * s
    dr.rectangle((ox, oy, ox + fw, oy + fh), outline="black", width=3)
    for i in range(1, shelves + 1):
        y = oy + fh * i / (shelves + 1)
        dr.line((ox, y, ox + fw, y), fill="black", width=2)
    dr.text((ox, 55), f"{name}: без фасадов", fill="black", font=f)
    dr.text((ox, 95), f"W={w} H={h}; shelves={shelves}", fill="black", font=small)
    dr.text((40, 750), "Схема без дверей; проверять полки и корпус.", fill="black", font=small)
    img.save(OUT / f"{name}_no_facades.png")


def main() -> int:
    for path in sorted(ROOT.glob("*.json")):
        if path.name.endswith("_BOM.json") or path.name == "BOM_SUMMARY.json":
            continue
        draw(path.stem, json.loads(path.read_text(encoding="utf-8")))
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
