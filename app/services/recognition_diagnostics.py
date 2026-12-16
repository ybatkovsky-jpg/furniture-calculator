"""Полная трассировка распознавания для Web-диагностики.

Трасса — это отдельный каталог на запуск. В нём сохраняются исходный
документ/страница, фактически отправленное модели изображение, промпт,
сырые ответы API, промежуточные объекты и итоговая разметка. Основной
расчётный конвейер не меняет своих результатов: трасса только наблюдает.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import re
import shutil
import time
import uuid
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
TRACE_DIR = ROOT / "data" / "recognition_diagnostics"
RUN_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _jsonable(value: Any, depth: int = 0) -> Any:
    """Превратить объекты трассы в JSON, не роняя сам конвейер."""
    if depth > 12:
        return str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _jsonable(dataclasses.asdict(value), depth + 1)
    if hasattr(value, "__dict__") and not isinstance(value, type):
        return _jsonable(vars(value), depth + 1)
    if isinstance(value, dict):
        return {str(k): _jsonable(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item, depth + 1) for item in value]
    return str(value)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(name).name)
    return cleaned.strip("._") or "file"


def valid_run_id(run_id: str) -> bool:
    return bool(run_id and RUN_ID_RE.fullmatch(run_id))


def trace_dir() -> Path:
    return TRACE_DIR


def run_directory(run_id: str, base: Path | None = None) -> Path | None:
    if not valid_run_id(run_id):
        return None
    root = (base or TRACE_DIR).resolve()
    target = (root / run_id).resolve()
    if root != target and root not in target.parents:
        return None
    return target if target.is_dir() else None


def load_run(run_id: str, base: Path | None = None) -> dict[str, Any] | None:
    directory = run_directory(run_id, base)
    if directory is None:
        return None
    path = directory / "trace.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def list_runs(base: Path | None = None, limit: int = 100) -> list[dict[str, Any]]:
    root = base or TRACE_DIR
    if not root.is_dir():
        return []
    summaries: list[dict[str, Any]] = []
    for child in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not child.is_dir() or not valid_run_id(child.name):
            continue
        data = load_run(child.name, root)
        if not data:
            continue
        stages = data.get("stages") or []
        modules = data.get("final_modules") or []
        summaries.append({
            "run_id": child.name,
            "started_at": data.get("started_at"),
            "finished_at": data.get("finished_at"),
            "status": data.get("status"),
            "elapsed_s": data.get("elapsed_s"),
            "source": data.get("source"),
            "project_id": data.get("project_id"),
            "page_index": data.get("page_index"),
            "model": data.get("model"),
            "provider": data.get("provider"),
            "owner": data.get("owner"),
            "prompt_version": data.get("prompt_version"),
            "stages": len(stages),
            "final_modules": len(modules),
            "error": data.get("error"),
        })
        if len(summaries) >= limit:
            break
    return summaries


def _bbox_pct_to_px(
    bbox: dict[str, Any], width: int, height: int
) -> tuple[float, float, float, float] | None:
    if not isinstance(bbox, dict):
        return None
    try:
        x = float(bbox.get("x"))
        y = bbox.get("y")
        w = float(bbox.get("w"))
        h = bbox.get("h")
        if y is None or h is None:
            return None
        y = float(y)
        h = float(h)
    except (TypeError, ValueError):
        return None
    if not all(isfinite(v) for v in (x, y, w, h)):
        return None
    return (
        x / 100.0 * width,
        y / 100.0 * height,
        (x + w) / 100.0 * width,
        (y + h) / 100.0 * height,
    )


def _facade_bbox(item: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    required = ("bbox_x_pct", "bbox_y_pct", "bbox_w_pct", "bbox_h_pct")
    if any(item.get(key) is None for key in required):
        return None
    try:
        return {
            "x": float(item["bbox_x_pct"]),
            "y": float(item["bbox_y_pct"]),
            "w": float(item["bbox_w_pct"]),
            "h": float(item["bbox_h_pct"]),
        }
    except (TypeError, ValueError):
        return None


def _overlay(
    image_path: Path,
    output_path: Path,
    *,
    raw_facades: list[dict[str, Any]] | None = None,
    modules: list[dict[str, Any]] | None = None,
    events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Нарисовать итоговую/промежуточную разметку поверх исходной страницы."""
    try:
        with Image.open(image_path) as source:
            image = source.convert("RGB")
    except (OSError, ValueError) as exc:
        logger.warning("Не удалось открыть изображение для overlay: %s", exc)
        return {"ok": False, "reason": str(exc)}
    width, height = image.size
    draw = ImageDraw.Draw(image)

    for facade in raw_facades or []:
        bbox = _facade_bbox(facade)
        if bbox is None:
            continue
        box = _bbox_pct_to_px(bbox, width, height)
        if box:
            draw.rectangle(box, outline=(40, 110, 255), width=2)
            kind = str(facade.get("kind") or facade.get("zone") or "")
            if kind:
                draw.text((box[0] + 2, box[1] + 2), kind[:16], fill=(40, 110, 255))

    for module in modules or []:
        bbox = module.get("bbox") if isinstance(module, dict) else None
        if not isinstance(bbox, dict):
            continue
        box = _bbox_pct_to_px(bbox, width, height)
        if not box:
            continue
        draw.rectangle(box, outline=(0, 145, 80), width=3)
        label = str(module.get("type") or "module")
        draw.text((box[0] + 3, box[1] + 3), label[:18], fill=(0, 100, 55))

    for event in events or []:
        if event.get("category") not in {"excluded", "merged", "changed"}:
            continue
        for obj in event.get("objects") or []:
            bbox = obj.get("bbox") if isinstance(obj, dict) else None
            if isinstance(bbox, dict):
                box = _bbox_pct_to_px(bbox, width, height)
            elif isinstance(obj, dict):
                facade_bbox = _facade_bbox(obj)
                box = _bbox_pct_to_px(facade_bbox, width, height) if facade_bbox else None
            else:
                box = None
            if box:
                color = (200, 40, 40) if event["category"] == "excluded" else (180, 100, 0)
                draw.rectangle(box, outline=color, width=2)
                reason = str(event.get("reason") or event["category"])[:28]
                draw.text((box[0] + 2, max(0, box[1] - 12)), reason, fill=color)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="JPEG", quality=90)
    return {
        "ok": True,
        "file": output_path.name,
        "width_px": width,
        "height_px": height,
        "raw_facades": len(raw_facades or []),
        "modules": len(modules or []),
    }


class RecognitionTrace:
    """Наблюдатель за одним запуском `analyze_page`."""

    def __init__(
        self,
        *,
        run_id: str | None = None,
        source_path: str | Path | None = None,
        source_document: str | Path | None = None,
        original_name: str | None = None,
        project_id: str | None = None,
        page_index: int | None = None,
        owner: str | None = None,
        base_dir: Path | None = None,
    ) -> None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        self.run_id = run_id or f"{stamp}-{uuid.uuid4().hex[:8]}"
        self.root = (base_dir or TRACE_DIR) / self.run_id
        self.images_dir = self.root / "images"
        self.files_dir = self.root / "files"
        self.root.mkdir(parents=True, exist_ok=True)
        self.images_dir.mkdir(exist_ok=True)
        self.files_dir.mkdir(exist_ok=True)
        self._started = time.perf_counter()
        self._pass = 0
        self._api_index = 0
        self.data: dict[str, Any] = {
            "run_id": self.run_id,
            "started_at": datetime.now(UTC).isoformat(),
            "finished_at": None,
            "status": "running",
            "elapsed_s": None,
            "source": None,
            "source_document": None,
            "original_name": original_name,
            "project_id": project_id,
            "page_index": page_index,
            "owner": owner,
            "model": None,
            "provider": None,
            "prompt": None,
            "prompt_version": None,
            "prompt_sha256": None,
            "images": [],
            "stages": [],
            "api": [],
            "events": [],
            "final_modules": [],
            "final_meta": {},
            "overlay": None,
            "error": None,
            "cost": None,
            "usage": [],
        }
        if source_path is not None:
            self.attach_source_page(Path(source_path))
        if source_document is not None:
            self.attach_source_document(Path(source_document))
        self._save()

    # ------------------------------------------------------------------
    # Файлы и метаданные
    # ------------------------------------------------------------------
    def _save(self) -> None:
        try:
            payload = _jsonable(self.data)
            tmp = self.root / "trace.json.tmp"
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.root / "trace.json")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить трассу %s: %s", self.run_id, exc)

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _register_image(
        self, name: str, *, width: int | None, height: int | None, extra: dict | None = None
    ) -> None:
        entry = {"name": name, "width_px": width, "height_px": height}
        if extra:
            entry.update(extra)
        self.data["images"].append(entry)

    def attach_source_page(self, path: Path) -> None:
        try:
            if not path.is_file():
                return
            target = self.files_dir / f"source_page{path.suffix.lower() or '.img'}"
            shutil.copy2(path, target)
            with Image.open(path) as image:
                width, height = image.size
            self.data["source"] = {
                "path": str(path),
                "name": path.name,
                "file": self._relative(target),
                "width_px": width,
                "height_px": height,
                "bytes": path.stat().st_size,
                "sha256": _sha256_file(path),
            }
            self._register_image(
                self._relative(target),
                width=width,
                height=height,
                extra={"role": "source_page"},
            )
            self._save()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить исходную страницу: %s", exc)

    def attach_source_document(self, path: Path) -> None:
        try:
            if not path.is_file():
                return
            target = self.files_dir / f"source_document{path.suffix.lower() or '.bin'}"
            if path.resolve() != target.resolve():
                shutil.copy2(path, target)
            self.data["source_document"] = {
                "path": str(path),
                "name": path.name,
                "file": self._relative(target),
                "bytes": path.stat().st_size,
                "sha256": _sha256_file(path),
            }
            self._save()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить исходный документ: %s", exc)

    def save_bytes(self, data: bytes, name: str, *, role: str | None = None) -> str | None:
        try:
            filename = _safe_name(name)
            if self._pass > 1:
                filename = f"p{self._pass}_{filename}"
            target = self.images_dir / filename
            target.write_bytes(data)
            width = height = None
            try:
                with Image.open(target) as image:
                    width, height = image.size
            except Exception:  # noqa: BLE001
                width = height = None
            self._register_image(
                self._relative(target),
                width=width,
                height=height,
                extra={
                    "role": role or "artifact",
                    "bytes": len(data),
                    "sha256": _sha256(data),
                },
            )
            self._save()
            return self._relative(target)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить изображение трассы: %s", exc)
            return None

    def save_image(self, image: Image.Image, name: str, *, role: str = "processed") -> str | None:
        try:
            filename = _safe_name(name)
            if self._pass > 1:
                filename = f"p{self._pass}_{filename}"
            target = self.images_dir / filename
            if target.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                target = target.with_suffix(".jpg")
            image.save(
                target,
                format="PNG" if target.suffix.lower() == ".png" else "JPEG",
                quality=90,
            )
            self._register_image(
                self._relative(target),
                width=image.width,
                height=image.height,
                extra={"role": role},
            )
            self._save()
            return self._relative(target)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить изображение трассы: %s", exc)
            return None

    def save_text(self, text: str, name: str) -> str | None:
        try:
            target = self.files_dir / _safe_name(name)
            target.write_text(text, encoding="utf-8")
            self._save()
            return self._relative(target)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить текст трассы: %s", exc)
            return None

    def save_json(self, data: Any, name: str) -> str | None:
        return self.save_text(
            json.dumps(_jsonable(data), ensure_ascii=False, indent=2), name
        )

    def _stage(self, name: str, **payload: Any) -> dict[str, Any]:
        stage = {
            "index": len(self.data["stages"]),
            "name": name,
            "pass": self._pass,
            "at": datetime.now(UTC).isoformat(),
            "elapsed_s": round(time.perf_counter() - self._started, 4),
            **payload,
        }
        self.data["stages"].append(stage)
        self._save()
        return stage

    def begin_pass(self, hint: str | None = None) -> int:
        self._pass += 1
        self._stage("pass_start", hint=hint)
        return self._pass

    def set_prompt(self, text: str, *, version: str | None = None) -> None:
        suffix = f"_pass{self._pass}" if self._pass > 1 else ""
        prompt_file = self.save_text(text, f"prompt{suffix}.txt")
        self.data["prompt"] = text
        self.data["prompt_version"] = version
        self.data["prompt_sha256"] = _sha256(text.encode("utf-8"))
        self.data.setdefault("prompts", []).append({
            "pass": self._pass,
            "version": version,
            "sha256": self.data["prompt_sha256"],
            "file": prompt_file,
            "text": text,
        })
        self._save()

    def stage(self, name: str, **payload: Any) -> None:
        self._stage(name, **payload)

    def event(
        self,
        category: str,
        *,
        stage: str,
        reason: str,
        objects: Any = None,
        result: Any = None,
    ) -> None:
        self.data["events"].append({
            "category": category,
            "stage": stage,
            "pass": self._pass,
            "reason": reason,
            "objects": _jsonable(objects) if objects is not None else [],
            "result": _jsonable(result) if result is not None else None,
        })
        self._save()

    def exclude(self, stage: str, reason: str, obj: Any) -> None:
        self.event("excluded", stage=stage, reason=reason, objects=[obj])

    def changed(self, stage: str, reason: str, before: Any, after: Any = None) -> None:
        self.event(
            "changed", stage=stage, reason=reason, objects=[before], result=after
        )

    def merged(self, stage: str, reason: str, objects: Any, result: Any = None) -> None:
        self.event("merged", stage=stage, reason=reason, objects=objects, result=result)

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------
    def record_api_request(
        self,
        *,
        provider: str,
        model: str,
        url: str,
        attempt: int,
        body: dict[str, Any],
    ) -> int:
        self._api_index += 1
        index = self._api_index
        safe_body = dict(body)
        messages = safe_body.get("messages")
        if isinstance(messages, list):
            safe_messages = []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                content = message.get("content")
                if isinstance(content, list):
                    safe_content = []
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "image_url":
                            url_value = (part.get("image_url") or {}).get("url") or ""
                            safe_content.append({
                                "type": "image_url",
                                "sha256": _sha256(str(url_value).encode("utf-8")),
                                "chars": len(str(url_value)),
                                "note": "изображение сохранено отдельно (images/)",
                            })
                        else:
                            safe_content.append(part)
                    safe_messages.append({**message, "content": safe_content})
                else:
                    safe_messages.append(message)
            safe_body["messages"] = safe_messages
        record = {
            "index": index,
            "kind": "request",
            "pass": self._pass,
            "provider": provider,
            "model": model,
            "url": url,
            "attempt": attempt,
            "at": datetime.now(UTC).isoformat(),
            "body": safe_body,
            "request_file": self.save_json(safe_body, f"api_{index:02d}_request.json"),
        }
        self.data["api"].append(record)
        self.data["model"] = model
        self.data["provider"] = provider
        self._save()
        return index

    def record_api_response(
        self,
        *,
        index: int,
        provider: str,
        model: str,
        status_code: int | None,
        raw_body: Any = None,
        text: str | None = None,
        usage: dict[str, Any] | None = None,
        elapsed_s: float | None = None,
        error: str | None = None,
    ) -> None:
        record = {
            "index": index,
            "kind": "response",
            "pass": self._pass,
            "provider": provider,
            "model": model,
            "status_code": status_code,
            "at": datetime.now(UTC).isoformat(),
            "elapsed_s": elapsed_s,
            "usage": usage or {},
            "cost": (usage or {}).get("cost"),
            "error": error,
        }
        if raw_body is not None:
            record["raw_file"] = self.save_json(
                raw_body, f"api_{index:02d}_response.json"
            )
        if text is not None:
            record["text_file"] = self.save_text(
                text, f"api_{index:02d}_raw_response.txt"
            )
        self.data["api"].append(record)
        if usage:
            self.data["usage"].append({
                "index": index, "provider": provider, "model": model, **usage,
            })
            if usage.get("cost") is not None:
                try:
                    current = float(self.data.get("cost") or 0)
                    self.data["cost"] = round(current + float(usage["cost"]), 6)
                except (TypeError, ValueError):
                    pass
        self._save()

    # ------------------------------------------------------------------
    # Завершение и итоговая разметка
    # ------------------------------------------------------------------
    def finalize(
        self,
        *,
        modules: Any = None,
        meta: dict[str, Any] | None = None,
        status: str = "completed",
        error: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        if modules is not None:
            self.data["final_modules"] = _jsonable(modules)
        if meta is not None:
            self.data["final_meta"] = _jsonable(meta)
        self.data["status"] = status
        if error:
            self.data["error"] = error
        self.data.update(_jsonable(extra))
        self.data["finished_at"] = datetime.now(UTC).isoformat()
        self.data["elapsed_s"] = round(time.perf_counter() - self._started, 4)
        if status in {"completed", "needs_dimensions"}:
            source = self.data.get("source") or {}
            source_file = source.get("file")
            if source_file:
                original = self.root / source_file
                raw_facades = self._raw_facades()
                overlay = _overlay(
                    original,
                    self.images_dir / "final_overlay.jpg",
                    raw_facades=raw_facades,
                    modules=self.data.get("final_modules") or [],
                    events=self.data.get("events") or [],
                )
                if overlay.get("ok"):
                    overlay["file"] = self._relative(
                        self.images_dir / "final_overlay.jpg"
                    )
                    overlay["role"] = "final_overlay"
                    self.data["overlay"] = overlay
                    self.data["images"].append({
                        "name": overlay["file"],
                        "width_px": overlay.get("width_px"),
                        "height_px": overlay.get("height_px"),
                        "role": "final_overlay",
                    })
        self._save()
        return self.data

    def _raw_facades(self) -> list[dict[str, Any]]:
        for stage in reversed(self.data.get("stages") or []):
            if stage.get("name") in {"parse_response", "cache_hit"}:
                facades = stage.get("raw_facades")
                if isinstance(facades, list):
                    return facades
        return []


__all__ = [
    "TRACE_DIR",
    "RecognitionTrace",
    "list_runs",
    "load_run",
    "run_directory",
    "valid_run_id",
]
