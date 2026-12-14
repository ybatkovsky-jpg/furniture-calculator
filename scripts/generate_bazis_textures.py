"""Сгенерировать физически правдоподобные процедурные текстуры БАЗИС."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "docs" / "bazis" / "textures"
SIZE = 512


def _noise(rng, size=SIZE, scale=32):
    coarse = rng.normal(0, 1, (size // scale + 1, size // scale + 1))
    image = Image.fromarray(
        ((coarse - coarse.min()) / (np.ptp(coarse) or 1.0) * 255).astype("uint8")
    )
    image = image.resize((size, size), Image.Resampling.BICUBIC)
    return np.asarray(image, dtype=np.float32) / 255.0


def _wood(name: str, base, grain, seed: int, vertical=False):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    coord = xx if vertical else yy
    waves = (np.sin(coord / 3.2 + _noise(rng) * 9.0) * 0.5 + 0.5)
    fine = _noise(rng, scale=8)
    shade = 0.86 + 0.16 * waves + 0.08 * (fine - 0.5)
    image = np.zeros((SIZE, SIZE, 3), dtype=np.float32)
    for channel in range(3):
        image[..., channel] = base[channel] * (1 - waves * 0.18) + grain[channel] * waves * 0.18
    image *= shade[..., None]
    _save(name, image)


def _solid(name: str, base, variation: float, seed: int, speckle=False):
    rng = np.random.default_rng(seed)
    noise = _noise(rng, scale=16) - 0.5
    image = np.empty((SIZE, SIZE, 3), dtype=np.float32)
    for channel in range(3):
        image[..., channel] = base[channel] * (1 + noise * variation)
    if speckle:
        mask = rng.random((SIZE, SIZE)) > 0.985
        image[mask] *= 0.72
    _save(name, image)


def _brushed(name: str, base, seed: int):
    rng = np.random.default_rng(seed)
    lines = rng.normal(0, 1, (SIZE, 1)).repeat(SIZE, axis=1)
    fine = rng.normal(0, 1, (SIZE, SIZE))
    image = np.empty((SIZE, SIZE, 3), dtype=np.float32)
    for channel in range(3):
        image[..., channel] = base[channel] * (1 + lines * 0.06 + fine * 0.015)
    _save(name, image)


def _floor(name: str, base, seed: int):
    rng = np.random.default_rng(seed)
    image = np.empty((SIZE, SIZE, 3), dtype=np.float32)
    for channel in range(3):
        image[..., channel] = base[channel] * (1 + (_noise(rng, scale=8) - 0.5) * 0.18)
    # Швы досок.
    for x in range(0, SIZE, 128):
        image[:, x:x + 2, :] *= 0.55
    for y in range(0, SIZE, 256):
        image[y:y + 2, :, :] *= 0.6
    for index, y0 in enumerate(range(0, SIZE, 256)):
        offset = (index % 2) * 128
        for x in range(offset, SIZE, 128):
            image[y0:y0 + 2, x:x + 2, :] *= 0.5
    _save(name, image)


def _tiles(name: str, base, grout, seed: int, cells: int = 4):
    rng = np.random.default_rng(seed)
    noise = _noise(rng, scale=18) - 0.5
    image = np.empty((SIZE, SIZE, 3), dtype=np.float32)
    for channel in range(3):
        image[..., channel] = base[channel] * (1 + noise * 0.08)
    step = SIZE // cells
    width = max(2, SIZE // 180)
    for index in range(cells + 1):
        position = min(SIZE - 1, index * step)
        image[:, position:position + width, :] = grout
        image[position:position + width, :, :] = grout
    # Лёгкий блик глазури по каждой плитке.
    for row in range(cells):
        for column in range(cells):
            y0 = row * step + width
            y1 = (row + 1) * step
            x0 = column * step + width
            x1 = (column + 1) * step
            image[y0:y1, x0:x1, :] *= 1.0 + 0.025 * np.sin(
                (np.arange(x0, x1) - x0) / max(1, x1 - x0) * np.pi
            )[None, :, None]
    _save(name, image)


def _stone(name: str, base, seed: int):
    rng = np.random.default_rng(seed)
    noise = _noise(rng, scale=24) - 0.5
    image = np.empty((SIZE, SIZE, 3), dtype=np.float32)
    for channel in range(3):
        image[..., channel] = base[channel] * (1 + noise * 0.035)
    # Крупные и мелкие вкрапления кварца.
    for count, radius, factor in ((38, 2, 0.82), (90, 1, 0.9)):
        for _ in range(count):
            y = int(rng.integers(radius, SIZE - radius))
            x = int(rng.integers(radius, SIZE - radius))
            image[y - radius:y + radius, x - radius:x + radius, :] *= factor
    _save(name, image)


def _save(name: str, image: np.ndarray):
    OUT.mkdir(parents=True, exist_ok=True)
    pixels = np.clip(image, 0, 255).astype("uint8")
    Image.fromarray(pixels, mode="RGB").save(OUT / name, optimize=True)
    print(name, pixels.shape)


def main():
    _wood("ldsp_tomle_white.png", (232, 228, 216), (205, 198, 180), 11, vertical=False)
    _wood("ldsp_lamarty_oak.png", (196, 160, 116), (120, 86, 54), 13, vertical=False)
    _wood("ldsp_egger_grey.png", (156, 151, 142), (96, 91, 84), 17, vertical=False)
    _solid("facade_pvc_white.png", (236, 232, 224), 0.035, 21)
    _solid("facade_acrylic_matte.png", (170, 180, 166), 0.025, 23)
    _solid("facade_acrylic_gloss.png", (52, 56, 64), 0.04, 27, speckle=True)
    _solid("countertop_graphite.png", (58, 61, 65), 0.09, 31, speckle=True)
    _brushed("metal_brushed.png", (175, 180, 185), 37)
    _floor("floor_wood.png", (150, 110, 74), 41)
    _solid("wall_plaster.png", (228, 224, 214), 0.025, 43)
    _solid("backsplash_tile.png", (198, 198, 193), 0.04, 47, speckle=False)
    # REAL-KITCHEN-02: декоры по материалам КП 29.06.
    _wood("ldsp_lamarty_white.png", (236, 233, 225), (218, 213, 200), 53, vertical=True)
    _solid("facade_evogloss_bianco.png", (241, 233, 217), 0.015, 57, speckle=False)
    _stone("countertop_grandex_d315.png", (231, 229, 220), 61)
    _tiles("backsplash_teal.png", (48, 105, 98), (31, 70, 66), 67, cells=4)
    _solid("appliance_black_glass.png", (9, 10, 12), 0.12, 71, speckle=False)


if __name__ == "__main__":
    main()
