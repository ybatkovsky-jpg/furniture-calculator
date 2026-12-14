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


if __name__ == "__main__":
    main()
