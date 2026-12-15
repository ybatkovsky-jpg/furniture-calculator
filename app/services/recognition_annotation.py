"""Хранилище bbox-разметки реальных чертежей.

Разметка ведётся в Web-интерфейсе; файлы — локальные JSON, исходные
изображения не копируются и не коммитятся. Спорные боксы помечаются
`disputed` и выгружаются технологу отдельно.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ANNOTATION_DIR = ROOT / "docs/bazis/recognition/annotations"
TASKS_PATH = ANNOTATION_DIR / "TASKS_2026-12-16.json"
REAL_DIR = ANNOTATION_DIR / "real"
EXPORT_PATH = ANNOTATION_DIR / "DISPUTED_FOR_TECHNOLOGIST.json"
ALLOWED_CLASSES = {
    "module", "door", "drawer", "shelf", "niche", "equipment", "decor",
}


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_tasks() -> list[dict[str, Any]]:
    if not TASKS_PATH.is_file():
        return []
    payload = _read_json(TASKS_PATH)
    return list(payload.get("tasks") or [])


def task_by_id(task_id: str) -> dict[str, Any] | None:
    return next(
        (task for task in load_tasks() if task.get("id") == task_id),
        None,
    )


def annotation_path(task_id: str) -> Path:
    return REAL_DIR / f"{task_id}.json"


def empty_annotation(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": task["id"],
        "image": task.get("image"),
        "split": task.get("split"),
        "scope": task.get("scope"),
        "classes": task.get("classes"),
        "labels": [],
        "disputed": [],
        "annotator": "",
        "updated_at": "",
    }


def load_annotation(task_id: str) -> dict[str, Any] | None:
    task = task_by_id(task_id)
    path = annotation_path(task_id)
    if task is None or not path.is_file():
        return None
    payload = _read_json(path)
    payload.setdefault("task_id", task_id)
    payload.setdefault("image", task.get("image"))
    payload.setdefault("split", task.get("split"))
    payload.setdefault("scope", task.get("scope"))
    payload.setdefault("classes", task.get("classes"))
    payload.setdefault("labels", [])
    payload.setdefault("disputed", [])
    return payload


def validate_labels(labels: Any) -> list[dict[str, Any]]:
    if not isinstance(labels, list):
        raise TypeError("labels должен быть списком")
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(labels, start=1):
        if not isinstance(item, dict):
            raise TypeError(f"бокс №{index}: ожидается объект")
        klass = str(item.get("class") or "").strip()
        if klass not in ALLOWED_CLASSES:
            raise ValueError(f"бокс №{index}: неизвестный класс {klass!r}")
        bbox = item.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            raise ValueError(f"бокс №{index}: bbox должен быть [x,y,w,h]")
        try:
            x, y, w, h = (float(value) for value in bbox)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"бокс №{index}: bbox не числа") from exc
        if w <= 0 or h <= 0 or x < 0 or y < 0:
            raise ValueError(f"бокс №{index}: координаты вне изображения")
        normalized.append({
            "class": klass,
            "bbox": [round(x, 2), round(y, 2), round(w, 2), round(h, 2)],
            "disputed": bool(item.get("disputed")),
            "comment": str(item.get("comment") or "").strip(),
            "source": str(item.get("source") or "web_annotation"),
        })
    return normalized


def save_annotation(
    task_id: str,
    payload: dict[str, Any],
    *,
    annotator: str = "",
) -> dict[str, Any]:
    task = task_by_id(task_id)
    if task is None:
        raise ValueError("неизвестная задача разметки")
    labels = validate_labels(payload.get("labels") or [])
    image_size = payload.get("image_size")
    if isinstance(image_size, (list, tuple)) and len(image_size) == 2:
        width, height = (float(value) for value in image_size)
        for item in labels:
            x, y, w, h = item["bbox"]
            if x + w > width + 0.5 or y + h > height + 0.5:
                raise ValueError(
                    f"бокс {item['class']} выходит за размер изображения"
                )
    now = datetime.now(UTC).isoformat()
    annotation = {
        "task_id": task_id,
        "image": task.get("image"),
        "split": task.get("split"),
        "scope": task.get("scope"),
        "classes": task.get("classes"),
        "labels": labels,
        "annotator": annotator,
        "updated_at": now,
    }
    REAL_DIR.mkdir(parents=True, exist_ok=True)
    annotation_path(task_id).write_text(
        json.dumps(annotation, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return annotation


def disputed_elements() -> list[dict[str, Any]]:
    rows = []
    for task in load_tasks():
        annotation = load_annotation(task["id"])
        if not annotation:
            continue
        for index, item in enumerate(annotation.get("labels") or []):
            if not item.get("disputed"):
                continue
            rows.append({
                "task_id": task["id"],
                "image": task.get("image"),
                "split": task.get("split"),
                "label_index": index,
                "class": item.get("class"),
                "bbox": item.get("bbox"),
                "comment": item.get("comment"),
            })
    return rows


def export_disputed() -> dict[str, Any]:
    rows = disputed_elements()
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "note": (
            "Только спорные боксы; остальные проверены и не требуют "
            "подтверждения технолога."
        ),
        "items": rows,
    }
    ANNOTATION_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return payload


def annotate_metadata(task_id: str) -> dict[str, Any]:
    annotation = load_annotation(task_id)
    if annotation is None:
        return {"annotated": False, "labels": 0, "disputed": 0}
    labels = annotation.get("labels") or []
    return {
        "annotated": True,
        "labels": len(labels),
        "disputed": sum(1 for item in labels if item.get("disputed")),
        "updated_at": annotation.get("updated_at", ""),
    }


__all__ = [
    "ALLOWED_CLASSES",
    "ANNOTATION_DIR",
    "EXPORT_PATH",
    "REAL_DIR",
    "TASKS_PATH",
    "annotate_metadata",
    "annotation_path",
    "disputed_elements",
    "empty_annotation",
    "export_disputed",
    "load_annotation",
    "load_tasks",
    "save_annotation",
    "task_by_id",
]
