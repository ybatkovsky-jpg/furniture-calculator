"""Двухуровневое распознавание: корпуса → увеличенные фрагменты.

Первый проход уже дал координаты корпусов (сохранённые наблюдения).
Второй проход анализирует увеличенный фрагмент каждого корпуса отдельно:
двери, ящики, стекло, ниши, технику и границы фасадов. Координаты
фрагмента переводятся обратно в проценты исходного листа.

Сетевой вызов вынесен в инъектируемый `crop_analyzer`: офлайн-проверка
идёт с детерминированной заглушкой, а боевой эксперимент делает ровно
один запрос на корпус без повторов и фолбэков.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any

from PIL import Image

from app.services.observation_grouping import (
    group_raw_observation,
)

logger = logging.getLogger(__name__)

CROP_PROMPT = """Ты — конструктор-технолог мебельной фабрики.
На изображении — ОДИН увеличенный корпус мебели, вырезанный с чертежа.
Определи его ряд, тип и ВСЕ видимые элементы фасада.

Верни ТОЛЬКО JSON:
{
  "row": "lower | upper | penal",
  "module_type": "lower_base | upper_base | penal | open_unit | lower_sink | lower_oven",
  "facades": [
    {
      "kind": "door | glass | drawer | niche | appliance | panel",
      "bbox_x_pct": 0..100,
      "bbox_y_pct": 0..100,
      "bbox_w_pct": 0..100,
      "bbox_h_pct": 0..100,
      "drawer_count": 1
    }
  ],
  "has_glass_facades": [],
  "drawer_indices": [],
  "drawer_counts": {},
  "confidence": "high | medium | low",
  "notes": "кратко"
}

Координаты bbox_*_pct — относительно ЭТОГО изображения (0–100).
Каждую створку двери, ящик, стеклянную дверь, нишу, технику и панель
указывай отдельным элементом facades с собственным bbox.
Горизонтальная линия внутри корпуса делит его на ящики: каждый фасад
ящика — отдельный kind="drawer"; количество одинаковых ящиков можно
передать в drawer_count или drawer_indices/drawer_counts (1-based).
Стеклянная дверь — kind="glass" (или door + индекс в has_glass_facades).
Открытая секция/ниша — kind="niche"; встроенная техника — kind="appliance".
row="upper" для навесных/витринных корпусов, row="penal" для высоких
шкафов, row="lower" для напольных баз.
Не выдумывай размеры в мм и не придумывай отсутствующие элементы."""


@dataclass
class CarcassCrop:
    group_index: int
    id: str
    zone: str
    bbox_pct: dict[str, float]
    crop_box_px: tuple[int, int, int, int]
    crop_path: Path
    upscale: float
    child_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "group_index": self.group_index,
            "id": self.id,
            "zone": self.zone,
            "bbox_pct": self.bbox_pct,
            "crop_box_px": list(self.crop_box_px),
            "crop_path": str(self.crop_path),
            "upscale": round(self.upscale, 3),
            "child_count": self.child_count,
        }


def _safe_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def build_crop_plan(
    image_path: str | Path,
    raw_observation: dict[str, Any],
    work_dir: str | Path,
    *,
    padding_pct: float = 3.0,
    min_long_side: int = 768,
    max_upscale: float = 3.5,
    carcass_ids: list[str] | None = None,
) -> list[CarcassCrop]:
    """Вырезать каждый корпус и увеличить фрагмент для второго прохода."""
    source = Path(image_path)
    target_dir = Path(work_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    groups, _ = group_raw_observation(raw_observation)
    with Image.open(source) as original:
        page_w, page_h = original.size
        rgb = original.convert("RGB")
        plan: list[CarcassCrop] = []
        for group_index, group in enumerate(groups):
            bbox = group.bbox_dict()
            x = _safe_number(bbox.get("x"))
            y = _safe_number(bbox.get("y"))
            w = _safe_number(bbox.get("w"))
            h = _safe_number(bbox.get("h"))
            if None in {x, y, w, h} or not w or not h or w <= 0 or h <= 0:
                continue
            assert x is not None and y is not None and w is not None and h is not None
            pad_x = max(3.0, padding_pct * page_w / 100.0)
            pad_y = max(3.0, padding_pct * page_h / 100.0)
            left = max(0, round(x / 100.0 * page_w - pad_x))
            top = max(0, round(y / 100.0 * page_h - pad_y))
            right = min(page_w, round((x + w) / 100.0 * page_w + pad_x))
            bottom = min(page_h, round((y + h) / 100.0 * page_h + pad_y))
            if right - left < 4 or bottom - top < 4:
                continue
            crop = rgb.crop((left, top, right, bottom))
            long_side = max(crop.width, crop.height)
            upscale = max(1.0, min(max_upscale, min_long_side / long_side))
            if upscale > 1.001:
                crop = crop.resize(
                    (
                        max(1, round(crop.width * upscale)),
                        max(1, round(crop.height * upscale)),
                    ),
                    Image.Resampling.LANCZOS,
                )
            crop_id = (
                str(carcass_ids[group_index])
                if carcass_ids and group_index < len(carcass_ids)
                and carcass_ids[group_index]
                else f"C{group_index + 1}"
            )
            safe_id = "".join(
                char if char.isalnum() or char in "_-" else "_"
                for char in crop_id
            ) or f"C{group_index + 1}"
            crop_path = target_dir / f"{safe_id}_crop.jpg"
            crop.save(crop_path, format="JPEG", quality=92)
            plan.append(CarcassCrop(
                group_index=group_index,
                id=crop_id,
                zone=group.zone,
                bbox_pct={"x": x, "y": y, "w": w, "h": h},
                crop_box_px=(left, top, right, bottom),
                crop_path=crop_path,
                upscale=upscale,
                child_count=len(group.children),
            ))
    return plan


def _extract_bbox(item: dict[str, Any]) -> tuple[float, float, float, float] | None:
    if "bbox_pct" in item:
        value = item.get("bbox_pct")
        if isinstance(value, (list, tuple)) and len(value) == 4:
            numbers = tuple(_safe_number(part) for part in value)
            if all(part is not None for part in numbers):
                x, y, w, h = numbers
                if w is not None and h is not None and w > 0 and h > 0:
                    return (float(x), float(y), float(w), float(h))
    candidates = (
        ("x", "y", "w", "h"),
        ("bbox_x_pct", "bbox_y_pct", "bbox_w_pct", "bbox_h_pct"),
        ("x_pct", "y_pct", "w_pct", "h_pct"),
    )
    for keys in candidates:
        if not all(item.get(key) is not None for key in keys):
            continue
        numbers = tuple(_safe_number(item.get(key)) for key in keys)
        if any(part is None for part in numbers):
            continue
        x, y, w, h = numbers
        if w is not None and h is not None and w > 0 and h > 0:
            return (float(x), float(y), float(w), float(h))
    return None


def _normalize_kind(value: Any) -> str:
    kind = str(value or "door").strip().lower()
    if kind in {"glass", "стекло"}:
        return "glass"
    if kind in {"drawer", "drawers", "ящик", "ящики"}:
        return "drawer"
    if kind in {"niche", "open", "открытая", "ниша"}:
        return "niche"
    if kind in {"appliance", "technic", "техника"}:
        return "appliance"
    if kind in {"panel", "панель"}:
        return "panel"
    return "door"


def _row_from_payload(payload: dict[str, Any], fallback: str) -> str:
    row = str(payload.get("row") or payload.get("zone") or "").strip().lower()
    if row in {"lower", "upper", "penal"}:
        return row
    module_type = str(payload.get("module_type") or payload.get("type") or "").lower()
    if module_type.startswith("upper"):
        return "upper"
    if module_type in {"penal", "wardrobe", "tall_cabinet"}:
        return "penal"
    if module_type.startswith("lower") or module_type in {"drawer_base", "open"}:
        return "lower"
    return fallback if fallback in {"lower", "upper", "penal"} else "lower"


def parse_crop_result(
    crop: CarcassCrop,
    result: dict[str, Any],
    page_size: tuple[int, int],
) -> dict[str, Any]:
    """Перевести координаты фрагмента обратно в координаты исходного листа."""
    payload = result.get("result") if isinstance(result.get("result"), dict) else result
    if not isinstance(payload, dict):
        raise TypeError("второй проход вернул не JSON-объект")
    row = _row_from_payload(payload, crop.zone)
    module_type = str(payload.get("module_type") or payload.get("type") or "").strip()
    raw_facades = payload.get("facades")
    if not isinstance(raw_facades, list):
        raw_facades = payload.get("fronts")
    if not isinstance(raw_facades, list):
        raw_facades = payload.get("elements")
    if not isinstance(raw_facades, list):
        raw_facades = []
    glass_indices = {
        int(value) for value in (payload.get("has_glass_facades") or [])
        if str(value).lstrip("-").isdigit()
    }
    drawer_counts: dict[int, int] = {}
    if isinstance(payload.get("drawer_counts"), dict):
        for key, value in payload["drawer_counts"].items():
            try:
                drawer_counts[int(key)] = max(1, int(value))
            except (TypeError, ValueError):
                continue
    page_w, page_h = page_size
    left, top, right, bottom = crop.crop_box_px
    crop_w = max(1, right - left)
    crop_h = max(1, bottom - top)
    mapped: list[dict[str, Any]] = []
    for position, item in enumerate(raw_facades, start=1):
        if not isinstance(item, dict):
            continue
        bbox = _extract_bbox(item)
        if bbox is None:
            continue
        x, y, w, h = bbox
        x = max(0.0, min(100.0, x))
        y = max(0.0, min(100.0, y))
        w = min(w, 100.0 - x) if x + w > 100.0 else w
        h = min(h, 100.0 - y) if y + h > 100.0 else h
        if w <= 0 or h <= 0:
            continue
        original_x = (left + x / 100.0 * crop_w) / page_w * 100.0
        original_y = (top + y / 100.0 * crop_h) / page_h * 100.0
        original_w = w / 100.0 * crop_w / page_w * 100.0
        original_h = h / 100.0 * crop_h / page_h * 100.0
        # Границы фрагмента не могут выходить за подтверждённый bbox
        # корпуса первого прохода: padding нужен только модели для контекста.
        group_x = _safe_number(crop.bbox_pct.get("x"))
        group_y = _safe_number(crop.bbox_pct.get("y"))
        group_w = _safe_number(crop.bbox_pct.get("w"))
        group_h = _safe_number(crop.bbox_pct.get("h"))
        if None not in {group_x, group_y, group_w, group_h}:
            assert group_x is not None and group_y is not None
            assert group_w is not None and group_h is not None
            clipped_left = max(original_x, group_x)
            clipped_top = max(original_y, group_y)
            clipped_right = min(
                original_x + original_w, group_x + group_w
            )
            clipped_bottom = min(
                original_y + original_h, group_y + group_h
            )
            if clipped_right > clipped_left and clipped_bottom > clipped_top:
                original_x = clipped_left
                original_y = clipped_top
                original_w = clipped_right - clipped_left
                original_h = clipped_bottom - clipped_top
        kind = _normalize_kind(
            item.get("kind") or item.get("element_kind") or item.get("type")
        )
        glass = kind == "glass" or position in glass_indices
        drawer_count = 0
        if kind == "drawer":
            try:
                drawer_count = max(
                    1,
                    int(
                        item.get("drawer_count")
                        or drawer_counts.get(position)
                        or 1
                    ),
                )
            except (TypeError, ValueError):
                drawer_count = 1
        mapped.append({
            "zone": row,
            "kind": "glass" if glass else kind,
            "bbox_x_pct": round(original_x, 3),
            "bbox_y_pct": round(original_y, 3),
            "bbox_w_pct": round(original_w, 3),
            "bbox_h_pct": round(original_h, 3),
            "is_corner": bool(item.get("is_corner", False)),
            "carcass_id": crop.id,
            "source_pass": 2,
            # Ненесущие элементы (ниши/панели) не превращаются в ящики из-за
            # случайного drawer_count/индекса в ответе модели.
            "drawer_count": drawer_count,
            "opening": item.get("opening") or item.get("handle_mode"),
            "id": f"{crop.id}_f{position}",
            "origin": "recognized",
            "synthetic": False,
        })
    return {
        "ok": bool(mapped),
        "row": row,
        "module_type": module_type or None,
        "facades": mapped,
        "confidence": payload.get("confidence"),
        "notes": str(payload.get("notes") or ""),
        "raw_facades_count": len(raw_facades),
        "mapped_count": len(mapped),
    }


def _raw_item_from_child(child: dict[str, Any], carcass_id: str) -> dict[str, Any]:
    bbox = child.get("bbox_pct") or {}
    kind = str(child.get("kind") or "door").lower()
    item = {
        "zone": child.get("zone") or "lower",
        "kind": kind,
        "bbox_x_pct": bbox.get("x", 0),
        "bbox_y_pct": bbox.get("y"),
        "bbox_w_pct": bbox.get("w", 0),
        "bbox_h_pct": bbox.get("h"),
        "is_corner": False,
        "carcass_id": carcass_id,
        "source_pass": 1,
        "drawer_count": child.get("drawer_count", 0),
        "is_glass": bool(child.get("is_glass")),
        "opening": child.get("opening"),
        "source_index": child.get("source_index"),
        "origin": child.get("origin") or "recognized",
        "synthetic": bool(child.get("synthetic", False)),
        "id": child.get("id") or (
            f"{carcass_id}_f"
            f"{child.get('source_index') or child.get('index') or 0}"
        ),
    }
    return item


def merge_two_level_raw(
    raw_observation: dict[str, Any],
    crop_results: dict[int, dict[str, Any]],
    *,
    carcass_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Собрать новый плоский ответ с координатами исходного изображения."""
    groups, _ = group_raw_observation(raw_observation)
    original_facades = raw_observation.get("facades")
    if not isinstance(original_facades, list):
        original_facades = []
    facades: list[dict[str, Any]] = []
    glass_indices: list[int] = []
    drawer_indices: list[int] = []
    drawer_counts: dict[str, int] = {}
    sources: list[dict[str, Any]] = []
    confirmed_carcasses: list[dict[str, Any]] = []
    valid_module_types = {
        "lower_base", "upper_base", "penal", "corner", "open_unit",
        "wardrobe", "table", "shelf_unit", "counter", "column", "tumbler",
    }
    for group_index, group in enumerate(groups):
        carcass_id = (
            str(carcass_ids[group_index])
            if carcass_ids and group_index < len(carcass_ids)
            and carcass_ids[group_index]
            else f"C{group_index + 1}"
        )
        parsed = crop_results.get(group_index)
        pass1_children = [
            _raw_item_from_child(child.child_dict(), carcass_id)
            for child in group.children
        ]
        pass1_door_like = any(
            str(item.get("kind") or "").lower() in {"door", "glass"}
            for item in pass1_children
        )
        pass2_children = (
            list(parsed["facades"])
            if parsed and parsed.get("ok") and parsed.get("facades")
            else []
        )
        pass2_door_like = any(
            str(item.get("kind") or "").lower() in {"door", "glass"}
            for item in pass2_children
        )
        source = "pass2"
        # Консервативный конфликт: второй проход не должен полностью
        # «стереть» уже подтверждённые двери, объявив корпус только
        # нишами/панелями. Появление стекла, наоборот, считаем уточнением
        # (увеличенный фрагмент мог показать стекло, невидимое на листе).
        conflict = pass1_door_like and not pass2_door_like
        if pass2_children and not conflict:
            children = [dict(item) for item in parsed["facades"]]
            used_pass2 = True
        else:
            children = pass1_children
            used_pass2 = False
            source = "pass1_fallback" if pass2_children else "pass1"
        for item in children:
            item["carcass_id"] = carcass_id
            facades.append(item)
            new_index = len(facades)
            kind = str(item.get("kind") or "door").lower()
            if kind == "glass" or item.get("is_glass"):
                glass_indices.append(new_index)
            drawer_count = item.get("drawer_count")
            try:
                count = max(1, int(drawer_count)) if drawer_count else 0
            except (TypeError, ValueError):
                count = 0
            if kind == "drawer":
                drawer_indices.append(new_index)
                drawer_counts[str(new_index)] = count or 1
        sources.append({
            "id": carcass_id,
            "used_pass2": used_pass2,
            "source": source,
            "children": len(children),
        })
        resolved_zone = (
            str(parsed.get("row") or group.zone)
            if used_pass2 else group.zone
        )
        resolved_type = None
        if used_pass2:
            candidate_type = str(parsed.get("module_type") or "").lower()
            if candidate_type in valid_module_types:
                resolved_type = candidate_type
        confirmed_carcasses.append({
            "id": carcass_id,
            "type": resolved_type or group.module_type_hint,
            "zone": resolved_zone,
            "bbox": group.bbox_dict(),
        })
    return {
        **{
            key: value for key, value in raw_observation.items()
            if key not in {
                "facades", "has_glass_facades", "drawer_indices", "drawer_counts",
            }
        },
        "facades": facades,
        "has_glass_facades": glass_indices,
        "drawer_indices": drawer_indices,
        "drawer_counts": drawer_counts,
        # Границы корпуса остаются из первого прохода; второй проход
        # уточняет фасады внутри них, но не сужает/не раздувает корпус.
        "confirmed_carcasses": confirmed_carcasses,
        "two_level_sources": sources,
        "pass1_facades_count": len(original_facades),
    }


async def run_two_level(
    image_path: str | Path,
    raw_observation: dict[str, Any],
    *,
    crop_analyzer: (
        Callable[[Path, CarcassCrop], Awaitable[dict[str, Any]] | dict[str, Any]]
        | None
    ) = None,
    work_dir: str | Path,
    max_requests: int | None = None,
    min_long_side: int = 768,
    max_upscale: float = 3.5,
    only_ids: list[str] | set[str] | None = None,
    existing_results: dict[int, dict[str, Any]] | None = None,
    reuse_existing: bool = False,
    carcass_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Пройти по корпусам и сделать не более одного запроса на корпус.

    `only_ids` ограничивает сетевые запросы выбранными корпусами:
    остальные корпуса используют уже сохранённые результаты
    (`existing_results`) либо наблюдения первого прохода. Так повторное
    уточнение одного корпуса не требует обработки всего документа.
    """
    with Image.open(image_path) as image:
        page_size = image.size
    plan = build_crop_plan(
        image_path,
        raw_observation,
        work_dir,
        min_long_side=min_long_side,
        max_upscale=max_upscale,
        carcass_ids=carcass_ids,
    )
    parsed_by_group: dict[int, dict[str, Any]] = {
        int(key): dict(value)
        for key, value in (existing_results or {}).items()
        if isinstance(value, dict)
    }
    selected = set(only_ids) if only_ids is not None else None
    selected_plan = [
        crop for crop in plan
        if selected is None or crop.id in selected
    ]
    if selected is not None and reuse_existing:
        selected_plan = [
            crop for crop in selected_plan
            if crop.group_index not in parsed_by_group
        ]
    limit = (
        len(selected_plan)
        if max_requests is None
        else min(len(selected_plan), max_requests)
    )
    crops: list[dict[str, Any]] = []
    total_requests = 0
    total_tokens = 0
    costs: list[float] = []
    for crop in selected_plan[:limit]:
        record: dict[str, Any] = {
            **crop.as_dict(),
            "request_count": 0,
            "ok": False,
            "error": None,
            "usage": {},
            "cost": None,
        }
        if crop.group_index in parsed_by_group and reuse_existing:
            record["ok"] = bool(parsed_by_group[crop.group_index].get("ok"))
            record["saved"] = True
            crops.append(record)
            continue
        if crop_analyzer is None:
            record["error"] = "нет сохранённого результата для выбранного корпуса"
            crops.append(record)
            continue
        total_requests += 1
        record["request_count"] = 1
        try:
            raw_result = await crop_analyzer(crop.crop_path, crop)
            if not isinstance(raw_result, dict):
                raise TypeError("анализатор фрагмента вернул не объект")
            usage = raw_result.get("usage") or {}
            if isinstance(usage, dict):
                record["usage"] = usage
                try:
                    total_tokens += int(usage.get("total_tokens") or 0)
                except (TypeError, ValueError):
                    pass
            cost = raw_result.get("cost")
            if cost is None and isinstance(usage, dict):
                cost = usage.get("cost")
            record["cost"] = cost
            if isinstance(cost, (int, float)):
                costs.append(float(cost))
            for key in ("provider", "model", "status_code", "response_id", "finish_reason"):
                if key in raw_result:
                    record[key] = raw_result[key]
            parsed = parse_crop_result(crop, raw_result, page_size)
            parsed_by_group[crop.group_index] = parsed
            record["ok"] = parsed["ok"]
            record["row"] = parsed["row"]
            record["module_type"] = parsed["module_type"]
            record["mapped_count"] = parsed["mapped_count"]
            record["raw_facades_count"] = parsed["raw_facades_count"]
            record["pass2"] = parsed
        except Exception as exc:  # noqa: BLE001 — один корпус не должен ронять остальные
            record["error"] = f"{type(exc).__name__}: {exc}"
            logger.warning("Второй проход %s не удался: %s", crop.id, exc)
        crops.append(record)
    merged = merge_two_level_raw(
        raw_observation, parsed_by_group, carcass_ids=carcass_ids
    )
    return {
        "status": "completed" if (crops or parsed_by_group) else "no_crops",
        "page_size_px": list(page_size),
        "plan": [crop.as_dict() for crop in plan],
        "crops": crops,
        "requests": total_requests,
        "max_requests": len(plan),
        "total_tokens": total_tokens,
        "cost": round(sum(costs), 6) if costs else None,
        "cost_note": (
            None if costs else "провайдер не вернул денежную стоимость; "
            "зафиксированы токены"
        ),
        "raw_observation": merged,
        "pass1_raw_observation": raw_observation,
        "crop_results": {
            str(key): value for key, value in parsed_by_group.items()
        },
    }


def make_single_request_crop_analyzer(
    *,
    analyzer: Any = None,
    provider: str | None = None,
    model: str | None = None,
) -> tuple[Callable[[Path, CarcassCrop], Awaitable[dict[str, Any]]], Any]:
    """Один запрос к существующей модели без повторов и фолбэков."""
    from app.services.image_analyzer import GeminiImageAnalyzer

    analyzer = analyzer or GeminiImageAnalyzer()
    targets = analyzer._unified_targets()
    chosen: tuple[str, str] | None = None
    for candidate_provider, candidate_model in targets:
        if provider and candidate_provider != provider:
            continue
        if model and candidate_model != model:
            continue
        chosen = (candidate_provider, candidate_model)
        break
    if chosen is None and targets:
        chosen = targets[0]
    if chosen is None:
        raise RuntimeError("нет доступной vision-модели для второго прохода")
    target_provider, target_model = chosen
    timeout = 900.0 if target_provider == "local" else 180.0

    async def call(crop_path: Path, crop: CarcassCrop) -> dict[str, Any]:
        import io

        with Image.open(crop_path) as image:
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=90)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": CROP_PROMPT},
                {"type": "image_url", "image_url": {
                    "url": f"data:image/jpeg;base64,{encoded}",
                }},
            ],
        }]
        body = analyzer._unified_body(target_provider, target_model, messages)
        url = analyzer._get_api_url(target_provider, target_model)
        headers = {
            "Authorization": f"Bearer {analyzer._get_api_key(target_provider)}",
            "Content-Type": "application/json",
        }
        client = await analyzer._get_client()
        response = await client.post(
            url, headers=headers, json=body, timeout=timeout,
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"HTTP {response.status_code}: {response.text[:300]}"
            )
        data = response.json()
        choice = data["choices"][0]
        text = choice.get("message", {}).get("content") or ""
        parsed = json.loads(analyzer._extract_json(text))
        return {
            "result": parsed,
            "usage": data.get("usage") or {},
            "cost": (data.get("usage") or {}).get("cost"),
            "provider": target_provider,
            "model": target_model,
            "status_code": response.status_code,
            "response_id": data.get("id"),
            "finish_reason": choice.get("finish_reason"),
        }

    return call, analyzer


__all__ = [
    "CROP_PROMPT",
    "CarcassCrop",
    "build_crop_plan",
    "make_single_request_crop_analyzer",
    "merge_two_level_raw",
    "parse_crop_result",
    "run_two_level",
]
