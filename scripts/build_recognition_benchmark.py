"""Независимый эталон: 10 реальных страниц аудита + 20 страниц из B3D.

Контрольные страницы рисуются по фактическим размерам и составу
библиотечных конструкций. Разметка берётся из B3D/features, а не из
ответов VLM; bbox и классы сохраняются в pixel-координатах.
"""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
AUDIT = (
    ROOT / "docs/bazis/recognition"
    / "RECOGNITION_AUDIT_10_2026-12-15.json"
)
LIBRARY = ROOT / "docs/bazis/working_library/library.json"
OUT_DIR = ROOT / "docs/bazis/recognition/benchmark"
IMAGES_DIR = OUT_DIR / "images"
OUT_JSON = OUT_DIR / "BENCHMARK_30_2026-12-15.json"

W, H = 1600, 1100
SCALE = 0.30
BASELINE = H - 95
LEFT = 110

MODULE_TYPES = (
    "L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1",
)
UPPER_TYPES = {"upper_glass", "upper"}
TALL_TYPES = {"tall_fridge"}

FONT_PATH = "C:/Windows/Fonts/arial.ttf"
BOLD_PATH = "C:/Windows/Fonts/arialbd.ttf"


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = Path(BOLD_PATH if bold else FONT_PATH)
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def _box_from_rect(x: float, y: float, w: float, h: float) -> list[float]:
    return [round(x, 2), round(y, 2), round(w, 2), round(h, 2)]


def _draw_module(
    draw: ImageDraw.ImageDraw,
    module: dict[str, Any],
    x: float,
    y_bottom: float,
) -> tuple[list[dict], dict]:
    """Нарисовать фронтальный вид модуля и вернуть объекты/мета."""
    features = (module.get("elements") or {}).get("features") or {}
    dims = module["dimensions_mm"]
    width_mm = float(dims["width"])
    height_mm = float(dims["height"])
    w = width_mm * SCALE
    h = height_mm * SCALE
    x0 = x
    y0 = y_bottom - h
    objects: list[dict] = []
    body_fill = (232, 226, 214)
    front_fill = (246, 242, 233)
    draw.rectangle([x0, y0, x0 + w, y0 + h], fill=body_fill, outline=(25, 25, 25), width=2)

    doors = int(features.get("doors") or 0)
    drawers = int(features.get("drawers") or 0)
    shelves = int(features.get("shelves") or 0)
    glass_shelves = int(features.get("glass_shelves") or 0)
    partitions = int(features.get("partitions") or 0)
    profiles = int(features.get("profiles_108") or 0)
    modules_objects: list[dict] = [{
        "class": "module",
        "bbox": _box_from_rect(x0, y0, w, h),
        "module_type": module.get("functional_type"),
    }]
    module_meta = {
        "module_id": module.get("real_module_id"),
        "width_mm": width_mm,
        "height_mm": height_mm,
        "doors": doors,
        "drawers": drawers,
        "shelves": shelves,
        "glass_shelves": glass_shelves,
        "visible_shelves": 0,
        "hidden_shelves": shelves,
        "niches": 0,
        "equipment": 0,
        "decor": 0,
    }

    inner_x0 = x0 + 4
    inner_x1 = x0 + w - 4
    inner_y0 = y0 + 4
    inner_y1 = y_bottom - 4

    if drawers:
        band_h = (inner_y1 - inner_y0) / drawers
        for index in range(drawers):
            by0 = inner_y0 + index * band_h
            by1 = by0 + band_h - 3
            draw.rectangle(
                [inner_x0, by0, inner_x1, by1],
                fill=front_fill, outline=(60, 60, 60), width=1,
            )
            objects.append({
                "class": "drawer",
                "bbox": _box_from_rect(
                    inner_x0, by0, inner_x1 - inner_x0, by1 - by0
                ),
                "module_type": module.get("functional_type"),
            })
    elif doors:
        door_w = (inner_x1 - inner_x0) / doors
        for index in range(doors):
            dx0 = inner_x0 + index * door_w + 1
            dx1 = dx0 + door_w - 2
            draw.rectangle(
                [dx0, inner_y0, dx1, inner_y1],
                fill=front_fill, outline=(45, 45, 45), width=1,
            )
            objects.append({
                "class": "door",
                "bbox": _box_from_rect(
                    dx0, inner_y0, dx1 - dx0, inner_y1 - inner_y0
                ),
                "module_type": module.get("functional_type"),
            })
    else:
        # Открытая ниша: например, корпус под духовой шкаф.
        nx0, nx1 = inner_x0 + 8, inner_x1 - 8
        ny0, ny1 = inner_y0 + 10, inner_y1 - 10
        draw.rectangle(
            [nx0, ny0, nx1, ny1],
            fill=(205, 195, 178), outline=(70, 70, 70), width=2,
        )
        objects.append({
            "class": "niche",
            "bbox": _box_from_rect(nx0, ny0, nx1 - nx0, ny1 - ny0),
            "module_type": module.get("functional_type"),
        })
        module_meta["niches"] = 1
        # Духовой шкаф внутри ниши.
        ox0, ox1 = nx0 + 20, nx1 - 20
        oy0, oy1 = ny0 + 30, ny1 - 100
        draw.rectangle(
            [ox0, oy0, ox1, oy1],
            fill=(45, 48, 52), outline=(15, 15, 15), width=2,
        )
        draw.rectangle(
            [ox0 + 12, oy0 + 12, ox1 - 12, oy0 + 42],
            fill=(88, 92, 98), outline=(150, 150, 150), width=1,
        )
        objects.append({
            "class": "equipment",
            "bbox": _box_from_rect(ox0, oy0, ox1 - ox0, oy1 - oy0),
            "equipment_type": "oven",
        })
        module_meta["equipment"] = 1

    # Внутренние полки за распашными дверями не видны на фронтальном
    # чертеже: их нельзя требовать от распознавания на этом листе.
    # Видимы полки открытых корпусов и стеклянных витрин.
    visible_shelves = glass_shelves + (shelves if not doors else 0)
    hidden_shelves = shelves - (shelves if not doors else 0)
    module_meta["visible_shelves"] = visible_shelves
    module_meta["hidden_shelves"] = hidden_shelves
    shelf_total = visible_shelves
    if shelf_total:
        for index in range(shelf_total):
            sy = inner_y0 + (inner_y1 - inner_y0) * (index + 1) / (shelf_total + 1)
            color = (
                (60, 130, 170)
                if (glass_shelves and index < glass_shelves)
                else (90, 90, 90)
            )
            # Полка показана утолщённой линией; bbox — её видимая полоса.
            draw.line(
                [inner_x0 + 4, sy, inner_x1 - 4, sy],
                fill=color, width=3,
            )
            objects.append({
                "class": "shelf",
                "bbox": _box_from_rect(inner_x0 + 4, sy - 3, inner_x1 - inner_x0 - 8, 6),
                "glass": bool(glass_shelves and index < glass_shelves),
            })
    if partitions:
        px = x0 + w / 2
        draw.line([px, inner_y0, px, inner_y1], fill=(70, 70, 70), width=3)
        objects.append({
            "class": "decor",
            "bbox": _box_from_rect(px - 2, inner_y0, 4, inner_y1 - inner_y0),
            "decor_type": "partition",
        })
        module_meta["decor"] += 1

    if module.get("functional_type") == "lower_sink":
        # Мойка на столешнице/в корпусе.
        sx0, sx1 = inner_x0 + 60, inner_x1 - 60
        sy0, sy1 = inner_y0 + 10, inner_y0 + 150
        draw.rounded_rectangle(
            [sx0, sy0, sx1, sy1], radius=18,
            fill=(190, 200, 205), outline=(80, 80, 80), width=2,
        )
        objects.append({
            "class": "equipment",
            "bbox": _box_from_rect(sx0, sy0, sx1 - sx0, sy1 - sy0),
            "equipment_type": "sink",
        })
        module_meta["equipment"] += 1
    if module.get("functional_type") == "tall_fridge":
        fx0, fx1 = inner_x0 + 20, inner_x1 - 20
        fy0, fy1 = inner_y0 + 40, inner_y0 + (inner_y1 - inner_y0) * 0.55
        draw.rectangle(
            [fx0, fy0, fx1, fy1],
            fill=(205, 210, 214), outline=(70, 70, 70), width=2,
        )
        objects.append({
            "class": "equipment",
            "bbox": _box_from_rect(fx0, fy0, fx1 - fx0, fy1 - fy0),
            "equipment_type": "fridge",
        })
        module_meta["equipment"] += 1
    if profiles:
        # Профиль 108 — декоративные вертикальные элементы у стекла.
        strip_w = max(3.0, w * 0.015)
        for index in range(profiles):
            px = inner_x0 + (inner_x1 - inner_x0) * (index + 0.5) / profiles
            draw.rectangle(
                [px - strip_w / 2, inner_y0, px + strip_w / 2, inner_y1],
                fill=(75, 76, 78), outline=None,
            )
            objects.append({
                "class": "decor",
                "bbox": _box_from_rect(
                    px - strip_w / 2, inner_y0, strip_w, inner_y1 - inner_y0
                ),
                "decor_type": "profile",
            })
        module_meta["decor"] += profiles
    all_module_objects = modules_objects + objects
    module_meta["objects"] = all_module_objects
    return all_module_objects, module_meta


def _generate_page(
    page_id: str,
    modules: list[dict[str, Any]],
    seed: int,
) -> tuple[Image.Image, dict[str, Any]]:
    rng = random.Random(seed)
    image = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    font = _font(20)
    bold = _font(24, bold=True)
    small = _font(15)
    all_objects: list[dict] = []
    module_meta: list[dict] = []
    materials: set[str] = set()

    lowers = [m for m in modules if m["functional_type"] not in UPPER_TYPES | TALL_TYPES]
    uppers = [m for m in modules if m["functional_type"] in UPPER_TYPES]
    talls = [m for m in modules if m["functional_type"] in TALL_TYPES]

    lower_width = sum(
        float(m["dimensions_mm"]["width"]) * SCALE for m in lowers
    )
    upper_width = sum(
        float(m["dimensions_mm"]["width"]) * SCALE for m in uppers
    )
    tall_width = sum(
        float(m["dimensions_mm"]["width"]) * SCALE for m in talls
    )
    total_width_px = max(lower_width, upper_width) + tall_width
    total_width_mm = (
        max(
            sum(float(m["dimensions_mm"]["width"]) for m in lowers),
            sum(float(m["dimensions_mm"]["width"]) for m in uppers),
        )
        + sum(float(m["dimensions_mm"]["width"]) for m in talls)
    )
    start_x = max(LEFT, (W - total_width_px) / 2)
    # Размерная линия сверху.
    draw.line([start_x, 105, start_x + total_width_px, 105], fill=(30, 30, 30), width=2)
    draw.line([start_x, 95, start_x, 115], fill=(30, 30, 30), width=2)
    draw.line([start_x + total_width_px, 95, start_x + total_width_px, 115], fill=(30, 30, 30), width=2)
    draw.text(
        (start_x + total_width_px / 2 - 40, 70),
        f"{int(round(total_width_mm))}",
        fill=(20, 20, 20), font=bold,
    )

    x = start_x
    for module in lowers:
        objects, meta = _draw_module(draw, module, x, BASELINE)
        all_objects.extend(objects)
        module_meta.append(meta)
        x += float(module["dimensions_mm"]["width"]) * SCALE
    x_upper = start_x
    for module in uppers:
        # Верхние модули стоят выше нижних.
        upper_bottom = (
            BASELINE - ((820 + 80) * SCALE) if lowers else BASELINE
        )
        objects, meta = _draw_module(draw, module, x_upper, upper_bottom)
        all_objects.extend(objects)
        module_meta.append(meta)
        x_upper += float(module["dimensions_mm"]["width"]) * SCALE
    x_tall = start_x + max(lower_width, upper_width)
    for module in talls:
        objects, meta = _draw_module(draw, module, x_tall, BASELINE)
        all_objects.extend(objects)
        module_meta.append(meta)
        x_tall += float(module["dimensions_mm"]["width"]) * SCALE

    for module in modules:
        functional = module.get("functional_type")
        features = (module.get("elements") or {}).get("features") or {}
        if functional in {"lower_base", "lower_oven", "lower_drawers", "lower_sink"}:
            materials.update({"ldsp", "hdf"})
        if functional in UPPER_TYPES:
            materials.update({"ldsp", "hdf", "glass"})
        if functional in TALL_TYPES:
            materials.update({"ldsp", "hdf", "facade"})
        if features.get("doors"):
            materials.add("glass" if functional in UPPER_TYPES else "facade")
        if features.get("profiles_108"):
            materials.update({"profile", "glass"})

    # Рамка листа и штамп.
    draw.rectangle([35, 35, W - 35, H - 30], outline=(30, 30, 30), width=2)
    draw.rectangle([35, H - 90, W - 35, H - 30], outline=(30, 30, 30), width=1)
    draw.text((55, H - 76), "ПРОМЕБЕЛЬ • технический чертёж", fill=(30, 30, 30), font=font)
    draw.text((W - 360, H - 76), f"Лист {page_id}", fill=(30, 30, 30), font=font)
    draw.text((55, 45), "Фронтальный вид", fill=(60, 60, 60), font=small)

    labels = {
        "width_mm": round(total_width_mm, 1),
        "doors": sum(meta["doors"] for meta in module_meta),
        "drawers": sum(meta["drawers"] for meta in module_meta),
        "modules": len(module_meta),
        "shelves": sum(meta["visible_shelves"] for meta in module_meta),
        "hidden_shelves": sum(meta["hidden_shelves"] for meta in module_meta),
        "niches": sum(meta["niches"] for meta in module_meta),
        "equipment": sum(meta["equipment"] for meta in module_meta),
        "decor": sum(meta["decor"] for meta in module_meta),
        "materials": sorted(materials),
        "objects": all_objects,
        "module_details": module_meta,
    }
    return image, labels


def _choose_modules(
    library: dict, rng: random.Random, index: int
) -> list[dict]:
    by_id = {
        row["real_module_id"]: row
        for row in library["constructions"]
    }
    # Гарантируем разнообразный состав: низ, верх, пенал, ящики, мойка, духовка.
    patterns = [
        ("L1", "U1"),
        ("L2", "U3"),
        ("L3", "U2"),
        ("L4", "T1"),
        ("L1", "L3", "U1"),
        ("L2", "L4", "U2"),
        ("L3", "L4", "U3"),
        ("L1", "L2", "L4", "U1"),
        ("L1", "L3", "U2", "T1"),
        ("L2", "L3", "U1", "U3"),
    ]
    pattern = patterns[index % len(patterns)]
    modules = [by_id[module_id] for module_id in pattern]
    # Иногда меняем состав, чтобы не было 20 одинаковых шаблонов.
    if index >= len(patterns):
        add_id = MODULE_TYPES[rng.randrange(len(MODULE_TYPES))]
        if add_id not in pattern:
            modules.append(by_id[add_id])
    return modules


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    library = json.loads(LIBRARY.read_text(encoding="utf-8"))
    rng = random.Random(20261215)
    items = []
    for item in audit["items"]:
        labels = item["labels"]
        items.append({
            "id": item["id"],
            "kind": "real_page",
            "image": str(
                (ROOT / "input_images" / item["image"]).relative_to(ROOT)
            ),
            "label_status": item["label_status"],
            "source": item["source"],
            "labels": {
                "width_mm": labels.get("total_width_mm"),
                "doors": labels.get("doors"),
                "drawers": labels.get("drawers"),
                "modules": labels.get("modules"),
                "shelves": labels.get("shelves"),
                "niches": labels.get("niches"),
                "materials": labels.get("materials"),
                "objects": [],
            },
        })
    for index in range(1, 21):
        modules = _choose_modules(library, rng, index - 1)
        page_id = f"CTRL-{index:02d}"
        image, labels = _generate_page(page_id, modules, 20261215 + index)
        image_path = IMAGES_DIR / f"{page_id}.png"
        image.save(image_path, format="PNG", optimize=True)
        items.append({
            "id": page_id,
            "kind": "controlled_b3d_page",
            "image": str(image_path.relative_to(ROOT)),
            "label_status": "b3d_ground_truth",
            "source": "docs/bazis/working_library/library.json",
            "labels": labels,
        })
    manifest = {
        "version": "2026-12-15",
        "description": (
            "Независимый набор: 10 реальных страниц с эталоном аудита и 20 "
            "контрольных технических листов, построенных по размерам и "
            "составу библиотечных B3D. Ответы VLM и кэш не использовались."
        ),
        "total": len(items),
        "real_pages": 10,
        "controlled_pages": 20,
        "classes": [
            "module", "door", "drawer", "shelf", "niche",
            "equipment", "decor",
        ],
        "generated_at": datetime.now(UTC).isoformat(),
        "items": items,
    }
    OUT_JSON.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({
        "total": len(items),
        "images_dir": str(IMAGES_DIR.relative_to(ROOT)),
        "manifest": str(OUT_JSON.relative_to(ROOT)),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
