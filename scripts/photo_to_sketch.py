"""Фото -> контур/сегментация/технический эскиз для VLM-эксперимента.

Классическое OpenCV; SAM2 не установлен. Разметка контуров автоматическая,
не ручная. Абсолютный масштаб не задаётся без контрольного размера.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02")
IN = ROOT / "vlm_input" / "kitchen_photo_300.png"
OUT = ROOT / "experiment"
OUT.mkdir(parents=True, exist_ok=True)
FONT = "C:/Windows/Fonts/arialbd.ttf"


def perspective(image: np.ndarray) -> tuple[np.ndarray, bool]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:10]:
        approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
        if len(approx) == 4 and cv2.contourArea(approx) > image.shape[0] * image.shape[1] * 0.2:
            best = approx
            break
    if best is None:
        return image, False
    src = best.reshape(4, 2).astype("float32")
    width = int(max(np.linalg.norm(src[0] - src[1]), np.linalg.norm(src[2] - src[3])))
    height = int(max(np.linalg.norm(src[0] - src[3]), np.linalg.norm(src[1] - src[2])))
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
    matrix = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(image, matrix, (width, height)), True


def contours(image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.bilateralFilter(gray, 9, 75, 75)
    edges = cv2.Canny(gray, 40, 120)
    kernel = np.ones((3, 3), np.uint8)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
    edges = cv2.dilate(edges, kernel, iterations=1)
    # Удаляем мелкий шум: оставляем компоненты > 0.02% площади.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(edges, 8)
    clean = np.zeros_like(edges)
    min_area = edges.shape[0] * edges.shape[1] * 0.0002
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] >= min_area:
            clean[labels == i] = 255
    canvas = np.full((*edges.shape, 3), 255, dtype=np.uint8)
    canvas[clean > 0] = (0, 0, 0)
    return canvas


def segmentation(image: np.ndarray) -> np.ndarray:
    small = cv2.resize(image, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    data = small.reshape((-1, 3)).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, labels, centers = cv2.kmeans(data, 6, None, criteria, 5, cv2.KMEANS_PP_CENTERS)
    centers = np.uint8(centers)
    quant = centers[labels.flatten()].reshape(small.shape)
    canvas = cv2.resize(quant, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_NEAREST)
    gray = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 30, 90)
    canvas[edges > 0] = (20, 20, 20)
    return canvas


def boxes(image: np.ndarray) -> list[dict]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    result = []
    h, w = image.shape[:2]
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        area = bw * bh
        if area < w * h * 0.005 or bw < w * 0.03 or bh < h * 0.03:
            continue
        if bw / max(bh, 1) > 8 or bh / max(bw, 1) > 8:
            continue
        result.append({"x": x, "y": y, "w": bw, "h": bh, "area": area})
    result.sort(key=lambda r: (-r["area"], r["y"], r["x"]))
    dedup = []
    for row in result:
        if any(abs(row["x"] - d["x"]) < 8 and abs(row["y"] - d["y"]) < 8 for d in dedup):
            continue
        dedup.append(row)
    return dedup[:40]


def sketch(image: np.ndarray, found: list[dict]) -> np.ndarray:
    canvas = np.full_like(image, 255)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.bilateralFilter(gray, 9, 75, 75), 40, 120)
    canvas[edges > 0] = (0, 0, 0)
    for i, box in enumerate(found, 1):
        cv2.rectangle(canvas, (box["x"], box["y"]), (box["x"] + box["w"], box["y"] + box["h"]), (30, 30, 30), 2)
        cv2.putText(canvas, str(i), (box["x"] + 4, box["y"] + 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    cv2.putText(canvas, "Visible contours; no absolute scale", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    return canvas


def save_svg(png: Path, found: list[dict], target: Path) -> None:
    data = base64.b64encode(png.read_bytes()).decode("ascii")
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1560" height="1400">',
             f'<image href="data:image/png;base64,{data}" x="0" y="0" width="1560" height="1400"/>']
    for i, box in enumerate(found, 1):
        parts.append(f'<rect x="{box["x"]}" y="{box["y"]}" width="{box["w"]}" height="{box["h"]}" fill="none" stroke="red" stroke-width="3"/>')
        parts.append(f'<text x="{box["x"] + 5}" y="{box["y"] + 25}" font-size="22" fill="red">{i}</text>')
    parts.append("</svg>")
    target.write_text("\n".join(parts), encoding="utf-8")


def main() -> int:
    image = cv2.imread(str(IN))
    if image is None:
        raise SystemExit(f"нет изображения: {IN}")
    warped, corrected = perspective(image)
    if corrected:
        cv2.imwrite(str(OUT / "A_original_rectified.png"), warped)
        base_image = warped
    else:
        cv2.imwrite(str(OUT / "A_original_rectified.png"), image)
        base_image = image
    contour = contours(base_image)
    seg = segmentation(base_image)
    found = boxes(base_image)
    tech = sketch(base_image, found)
    cv2.imwrite(str(OUT / "A_original.png"), base_image)
    cv2.imwrite(str(OUT / "B_contour.png"), contour)
    cv2.imwrite(str(OUT / "C_segmentation.png"), seg)
    cv2.imwrite(str(OUT / "technical_sketch.png"), tech)
    # D: три панели рядом, чтобы VLM видел и фото, и структуру.
    panel_h = max(base_image.shape[0], contour.shape[0], seg.shape[0])
    panel_w = base_image.shape[1] + contour.shape[1] + seg.shape[1]
    combined = np.full((panel_h, panel_w, 3), 255, dtype=np.uint8)
    x = 0
    for panel, label in ((base_image, "A"), (contour, "B"), (seg, "C")):
        combined[: panel.shape[0], x : x + panel.shape[1]] = panel
        cv2.putText(combined, label, (x + 10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
        x += panel.shape[1]
    cv2.imwrite(str(OUT / "D_combined.png"), combined)
    save_svg(OUT / "technical_sketch.png", found, OUT / "technical_sketch.svg")
    payload = {
        "input": str(IN),
        "perspective_corrected": corrected,
        "scale": {"mm_per_px": None, "note": "контрольный размер не задан; абсолютные размеры не восстанавливались"},
        "visible_contours": found,
        "modules": [{"id": i, **box, "visible": True, "assumption": "контур, тип не подтверждён"} for i, box in enumerate(found, 1)],
        "hidden": [],
        "note": "нумерация контуров автоматическая; это не подтверждённые мебельные модули",
    }
    (OUT / "sketch.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"contours": len(found), "corrected": corrected, "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
