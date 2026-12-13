"""Постоянный локальный CV-сервис: модели загружаются один раз.

Запуск: .venv\\Scripts\\python.exe scripts/cv_service.py
Проверка: GET /health, POST /detect {"path": "..."}
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import torch
from fastapi import FastAPI
from pydantic import BaseModel

BASE = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02\experiment")
PROMPT = (
    "kitchen cabinet. glass cabinet. cabinet door. drawer. countertop. "
    "refrigerator. oven. stove. range hood."
)
app = FastAPI(title="Furniture CV service")
STATE: dict[str, Any] = {"ready": False, "cold_start_s": None, "warm_times_s": []}


class DetectRequest(BaseModel):
    path: str


@app.on_event("startup")
def load_models() -> None:
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
    from ultralytics import SAM

    started = time.perf_counter()
    STATE["processor"] = AutoProcessor.from_pretrained("IDEA-Research/grounding-dino-tiny")
    STATE["dino"] = AutoModelForZeroShotObjectDetection.from_pretrained(
        "IDEA-Research/grounding-dino-tiny"
    ).eval()
    STATE["sam"] = SAM("sam2_t.pt")
    STATE["cold_start_s"] = round(time.perf_counter() - started, 1)
    STATE["ready"] = True


@app.get("/health")
def health() -> dict:
    return {"ready": STATE["ready"], "cold_start_s": STATE["cold_start_s"],
            "warm_jobs": len(STATE["warm_times_s"]), "warm_times_s": STATE["warm_times_s"]}


@app.post("/detect")
def detect(request: DetectRequest) -> dict:
    from PIL import Image
    from transformers import AutoProcessor

    if not STATE["ready"]:
        return {"error": "not_ready"}
    started = time.perf_counter()
    image = Image.open(request.path).convert("RGB")
    processor: AutoProcessor = STATE["processor"]
    inputs = processor(images=image, text=PROMPT, return_tensors="pt")
    with torch.no_grad():
        outputs = STATE["dino"](**inputs)
    result = processor.post_process_grounded_object_detection(
        outputs, inputs.input_ids, threshold=0.18, text_threshold=0.18,
        target_sizes=[image.size[::-1]],
    )[0]
    boxes = [[round(float(v), 1) for v in box] for box in result["boxes"]]
    objects = [{"label": str(label), "score": round(float(score), 3), "box": box}
               for box, score, label in zip(boxes, result["scores"], result["labels"])]
    sam_result = STATE["sam"](request.path, bboxes=boxes, verbose=False)[0]
    masks = len(sam_result.masks.data) if sam_result.masks is not None else 0
    elapsed = round(time.perf_counter() - started, 2)
    STATE["warm_times_s"].append(elapsed)
    (BASE / "CV_SERVICE_LAST.json").write_text(
        json.dumps({"objects": objects, "masks": masks, "elapsed_s": elapsed},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return {"objects": len(objects), "masks": masks, "elapsed_s": elapsed,
            "cold_start_s": STATE["cold_start_s"]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8014)
