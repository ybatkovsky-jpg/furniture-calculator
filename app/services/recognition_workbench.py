"""Состояние рабочего стола распознавания и ручные правки корпусов.

Модуль не вызывает vision-модель. Он превращает сохранённые наблюдения в
редактируемые корпуса, поддерживает объединение/разделение/удаление/
добавление и пересобрать метрический результат тем же путём, что и
`reprocess_observation`.

Исходные ID фасадов (`source_index`) и происхождение элементов
(`recognized`/`proposed`/`confirmed`) сохраняются при всех операциях.
"""

from __future__ import annotations

import copy
from math import isfinite
from typing import Any

from app.services.observation_grouping import group_raw_observation

WORKBENCH_VERSION = "stage8-1"
ORIGINS = {"recognized", "proposed", "confirmed"}


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if isfinite(number) else default


def _bbox(value: Any) -> dict[str, float] | None:
    if isinstance(value, dict):
        x = _number(value.get("x"), float("nan"))
        y = _number(value.get("y"), float("nan"))
        w = _number(value.get("w"), float("nan"))
        h = _number(value.get("h"), float("nan"))
    elif isinstance(value, (list, tuple)) and len(value) == 4:
        x, y, w, h = (_number(part, float("nan")) for part in value)
    else:
        return None
    if not all(isfinite(part) for part in (x, y, w, h)):
        return None
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        return None
    return {"x": round(x, 3), "y": round(y, 3),
            "w": round(w, 3), "h": round(h, 3)}


def _union_bbox(boxes: list[dict[str, float]]) -> dict[str, float]:
    left = min(box["x"] for box in boxes)
    top = min(box["y"] for box in boxes)
    right = max(box["x"] + box["w"] for box in boxes)
    bottom = max(box["y"] + box["h"] for box in boxes)
    return {
        "x": round(left, 3), "y": round(top, 3),
        "w": round(right - left, 3), "h": round(bottom - top, 3),
    }


def _child_from_dict(item: dict[str, Any], fallback_id: int) -> dict[str, Any]:
    bbox = _bbox(item.get("bbox_pct") or item) or {
        "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0,
    }
    source_index = item.get("source_index")
    if source_index is None:
        source_index = fallback_id
    try:
        source_index = int(source_index)
    except (TypeError, ValueError):
        source_index = fallback_id
    origin = str(item.get("origin") or "recognized")
    if origin not in ORIGINS:
        origin = "recognized"
    return {
        "id": source_index,
        "source_index": source_index,
        "index": item.get("index"),
        "kind": str(item.get("kind") or "panel"),
        "zone": str(item.get("zone") or "lower"),
        "bbox_pct": bbox,
        "width_mm": item.get("width_mm"),
        "height_mm": item.get("height_mm"),
        "drawer_count": int(item.get("drawer_count") or 0),
        "opening": item.get("opening"),
        "is_glass": bool(item.get("is_glass")),
        "is_corner": bool(item.get("is_corner")),
        "origin": origin,
        "synthetic": bool(item.get("synthetic")),
    }


def _child_from_raw_facade(
    item: dict[str, Any], fallback_id: int
) -> dict[str, Any] | None:
    """Превратить плоское наблюдение (bbox_x_pct/...) в дочерний элемент."""
    try:
        box = {
            "x": float(item.get("bbox_x_pct", 0)),
            "y": float(item.get("bbox_y_pct", 0)),
            "w": float(item.get("bbox_w_pct", 0)),
            "h": float(item.get("bbox_h_pct", 0)),
        }
    except (TypeError, ValueError):
        return None
    if box["w"] <= 0 or box["h"] <= 0:
        return None
    fallback = item.get("source_index")
    try:
        source_index = int(fallback) if fallback is not None else fallback_id
    except (TypeError, ValueError):
        source_index = fallback_id
    if source_index <= 0:
        source_index = fallback_id
    origin = str(item.get("origin") or "recognized")
    if origin not in ORIGINS:
        origin = "recognized"
    return {
        "id": source_index,
        "source_index": source_index,
        "index": item.get("index"),
        "kind": str(item.get("kind") or "door"),
        "zone": str(item.get("zone") or "lower"),
        "bbox_pct": {key: round(value, 3) for key, value in box.items()},
        "width_mm": item.get("width_mm"),
        "height_mm": item.get("height_mm"),
        "drawer_count": int(item.get("drawer_count") or 0),
        "opening": item.get("opening"),
        "is_glass": bool(item.get("is_glass")),
        "is_corner": bool(item.get("is_corner")),
        "origin": origin,
        "synthetic": bool(item.get("synthetic")),
    }


def build_workbench_state(
    raw: dict[str, Any], *, zone_type: str | None = None
) -> dict[str, Any]:
    """Начальное состояние: корпуса и их содержимое из сохранённых наблюдений."""
    if not isinstance(raw, dict):
        raise TypeError("наблюдение должно быть JSON-объектом")
    groups, accounting = group_raw_observation(raw)
    carcasses: list[dict[str, Any]] = []
    next_child_id = 1
    for group_index, group in enumerate(groups, start=1):
        bbox = group.bbox_dict()
        box = _bbox(bbox) or {"x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}
        children = []
        for child in group.children:
            item = child.child_dict()
            child_data = _child_from_dict(item, next_child_id)
            next_child_id = max(next_child_id, child_data["source_index"] + 1)
            children.append(child_data)
        carcasses.append({
            "id": f"C{group_index}",
            "zone": group.zone,
            "type": group.module_type_hint,
            "bbox_pct": box,
            "children": children,
            "origin": group.origin,
            "confirmed": group.origin == "confirmed",
            "notes": list(group.notes),
            "explicit": bool(group.explicit),
        })
    return {
        "version": WORKBENCH_VERSION,
        "zone_type": zone_type or raw.get("zone_type"),
        "raw_observation": copy.deepcopy(raw),
        "carcasses": carcasses,
        "next_child_id": next_child_id,
        "dimensions": {},
        "modules": [],
        "modules_edited": False,
        "confirmed_dimensions": False,
        "confirmed_by": None,
        "refinement": {
            "crop_results": {},
            "requests": 0,
            "total_tokens": 0,
            "cost": None,
        },
        "observation_accounting": accounting,
    }


def state_to_raw(state: dict[str, Any]) -> dict[str, Any]:
    """Собрать наблюдение с подтверждёнными границами и ID дочерних элементов."""
    raw = copy.deepcopy(state.get("raw_observation") or {})
    raw.pop("carcasses", None)
    raw.pop("modules", None)
    facades: list[dict[str, Any]] = []
    glass_indices: list[int] = []
    drawer_indices: list[int] = []
    drawer_counts: dict[str, int] = {}
    confirmed_carcasses: list[dict[str, Any]] = []
    for carcass in state.get("carcasses") or []:
        carcass_id = str(carcass.get("id") or "")
        box = _bbox(carcass.get("bbox_pct"))
        if not carcass_id or box is None:
            continue
        confirmed_carcasses.append({
            "id": carcass_id,
            "type": carcass.get("type"),
            "zone": carcass.get("zone") or "lower",
            "bbox": box,
        })
        for child in carcass.get("children") or []:
            child_box = _bbox(child.get("bbox_pct"))
            if child_box is None:
                continue
            position = len(facades) + 1
            kind = str(child.get("kind") or "panel").lower()
            item = {
                "zone": child.get("zone") or carcass.get("zone") or "lower",
                "kind": kind,
                "bbox_x_pct": child_box["x"],
                "bbox_y_pct": child_box["y"],
                "bbox_w_pct": child_box["w"],
                "bbox_h_pct": child_box["h"],
                "is_corner": bool(child.get("is_corner")),
                "carcass_id": carcass_id,
                "source_index": child.get("source_index") or child.get("id"),
                "origin": child.get("origin") or "recognized",
                "synthetic": bool(child.get("synthetic")),
                "drawer_count": int(child.get("drawer_count") or 0),
                "opening": child.get("opening"),
            }
            facades.append(item)
            if kind == "glass" or child.get("is_glass"):
                glass_indices.append(position)
            if kind == "drawer":
                drawer_indices.append(position)
                drawer_counts[str(position)] = max(
                    1, int(child.get("drawer_count") or 1)
                )
    raw["facades"] = facades
    raw["has_glass_facades"] = glass_indices
    raw["drawer_indices"] = drawer_indices
    raw["drawer_counts"] = drawer_counts
    raw["confirmed_carcasses"] = confirmed_carcasses
    return raw


def _unique_id(state: dict[str, Any], preferred: str) -> str:
    used = {
        str(carcass.get("id"))
        for carcass in state.get("carcasses") or []
    }
    if preferred not in used:
        return preferred
    number = len(used) + 1
    while f"C{number}" in used:
        number += 1
    return f"C{number}"


def _find_carcass(state: dict[str, Any], carcass_id: str) -> tuple[int, dict[str, Any]]:
    for index, carcass in enumerate(state.get("carcasses") or []):
        if str(carcass.get("id")) == str(carcass_id):
            return index, carcass
    raise ValueError(f"корпус {carcass_id} не найден")


def _drop_crop_results(state: dict[str, Any], *ids: str) -> None:
    refinement = state.setdefault("refinement", {})
    results = refinement.get("crop_results")
    if isinstance(results, dict):
        for carcass_id in ids:
            results.pop(str(carcass_id), None)


def apply_edit(state: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Применить ручное действие к корпусам и вернуть новое состояние."""
    action = str(payload.get("action") or "").strip().lower()
    result = copy.deepcopy(state)
    carcasses = result.setdefault("carcasses", [])
    if action == "merge":
        ids = [str(value) for value in payload.get("ids") or []]
        if len(ids) < 2:
            raise ValueError("для объединения нужны минимум два корпуса")
        found = [_find_carcass(result, carcass_id) for carcass_id in ids]
        found.sort(key=lambda item: item[0])
        position = found[0][0]
        targets = [item[1] for item in found]
        boxes = [
            _bbox(target.get("bbox_pct"))
            for target in targets
        ]
        if any(box is None for box in boxes):
            raise ValueError("у объединяемых корпусов нет корректных границ")
        children: list[dict[str, Any]] = []
        for target in targets:
            children.extend(copy.deepcopy(target.get("children") or []))
        id_set = set(ids)
        remaining = [
            carcass for carcass in carcasses
            if str(carcass.get("id")) not in id_set
        ]
        new_id = _unique_id(
            {"carcasses": remaining},
            str(payload.get("id") or targets[0].get("id") or "C1"),
        )
        merged = {
            "id": new_id,
            "zone": str(payload.get("zone") or targets[0].get("zone") or "lower"),
            "type": str(payload.get("type") or targets[0].get("type") or "lower_base"),
            "bbox_pct": _union_bbox([box for box in boxes if box is not None]),
            "children": children,
            "origin": "confirmed",
            "confirmed": True,
            "notes": ["корпуса объединены менеджером"],
            "explicit": True,
        }
        carcasses[:] = remaining
        carcasses.insert(min(position, len(carcasses)), merged)
        _drop_crop_results(result, *ids)
        result["confirmed_by"] = str(payload.get("manager") or result.get("confirmed_by") or "")
    elif action == "split":
        carcass_id = str(payload.get("id") or "")
        index, target = _find_carcass(result, carcass_id)
        box = _bbox(target.get("bbox_pct"))
        if box is None:
            raise ValueError("у корпуса нет корректных границ")
        axis = str(payload.get("axis") or "x").lower()
        if axis not in {"x", "y"}:
            raise ValueError("axis должен быть x или y")
        parts_payload = payload.get("parts")
        boxes: list[dict[str, float]] = []
        if isinstance(parts_payload, list):
            for part in parts_payload[:2]:
                part_box = _bbox(part.get("bbox_pct") if isinstance(part, dict) else part)
                if part_box is None:
                    raise ValueError("некорректные границы части")
                boxes.append(part_box)
        if len(boxes) != 2:
            fraction = _number(payload.get("fraction"), 0.5)
            if not (0.05 < fraction < 0.95):
                fraction = 0.5
            if axis == "x":
                first_w = round(box["w"] * fraction, 3)
                boxes = [
                    {**box, "w": first_w},
                    {**box, "x": round(box["x"] + first_w, 3),
                     "w": round(box["w"] - first_w, 3)},
                ]
            else:
                first_h = round(box["h"] * fraction, 3)
                boxes = [
                    {**box, "h": first_h},
                    {**box, "y": round(box["y"] + first_h, 3),
                     "h": round(box["h"] - first_h, 3)},
                ]
        if any(part["w"] <= 0 or part["h"] <= 0 for part in boxes):
            raise ValueError("части корпуса получились нулевого размера")
        children = list(target.get("children") or [])
        explicit_children = [
            part.get("child_ids") if isinstance(part, dict) else None
            for part in (parts_payload or [])
        ]
        groups_children: list[list[dict[str, Any]]] = [[], []]
        if all(isinstance(value, list) for value in explicit_children) and any(explicit_children):
            assigned = {str(value) for value in explicit_children[0]} | {
                str(value) for value in explicit_children[1]
            }
            for child in children:
                if str(child.get("id")) in assigned:
                    side = 0 if str(child.get("id")) in {
                        str(value) for value in explicit_children[0]
                    } else 1
                    groups_children[side].append(copy.deepcopy(child))
        else:
            for child in children:
                child_box = _bbox(child.get("bbox_pct"))
                if child_box is None:
                    groups_children[0].append(copy.deepcopy(child))
                    continue
                center = (
                    child_box["x"] + child_box["w"] / 2
                    if axis == "x"
                    else child_box["y"] + child_box["h"] / 2
                )
                border = (
                    boxes[0]["x"] + boxes[0]["w"]
                    if axis == "x"
                    else boxes[0]["y"] + boxes[0]["h"]
                )
                groups_children[0 if center <= border else 1].append(
                    copy.deepcopy(child)
                )
        preferred_ids = payload.get("new_ids") or []
        used_ids = {
            str(item.get("id"))
            for item in carcasses
            if str(item.get("id")) != carcass_id
        }
        new_ids: list[str] = []
        for number, side in enumerate(("a", "b")):
            preferred = (
                str(preferred_ids[number])
                if isinstance(preferred_ids, list)
                and len(preferred_ids) > number
                and preferred_ids[number]
                else f"{carcass_id}{side}"
            )
            if preferred in used_ids:
                counter = len(used_ids) + 1
                while f"C{counter}" in used_ids:
                    counter += 1
                preferred = f"C{counter}"
            used_ids.add(preferred)
            new_ids.append(preferred)
        new_carcasses = []
        for number, part_box in enumerate(boxes):
            new_carcasses.append({
                "id": new_ids[number],
                "zone": str(payload.get("zone") or target.get("zone") or "lower"),
                "type": str(payload.get("type") or target.get("type") or "lower_base"),
                "bbox_pct": part_box,
                "children": groups_children[number],
                "origin": "confirmed",
                "confirmed": True,
                "notes": ["корпус разделён менеджером"],
                "explicit": True,
            })
        carcasses[index:index + 1] = new_carcasses
        _drop_crop_results(result, carcass_id)
    elif action == "delete":
        ids = payload.get("ids")
        if not isinstance(ids, list):
            ids = [payload.get("id")]
        ids = [str(value) for value in ids if value]
        if not ids:
            raise ValueError("не указан корпус для удаления")
        for carcass_id in ids:
            _find_carcass(result, carcass_id)
        id_set = set(ids)
        carcasses[:] = [
            carcass for carcass in carcasses
            if str(carcass.get("id")) not in id_set
        ]
        _drop_crop_results(result, *ids)
    elif action == "add":
        box = _bbox(payload.get("bbox_pct") or payload.get("bbox"))
        if box is None:
            raise ValueError("для нового корпуса укажите корректные границы bbox_pct")
        new_id = _unique_id(result, str(payload.get("id") or "C1"))
        children = []
        raw_children = payload.get("children") if isinstance(payload.get("children"), list) else []
        next_child = int(result.get("next_child_id") or 1)
        for raw_child in raw_children:
            if not isinstance(raw_child, dict):
                continue
            raw_child = copy.deepcopy(raw_child)
            child_box = _bbox(
                raw_child.get("bbox_pct") or raw_child.get("bbox")
            )
            if child_box is None:
                raise ValueError("у дочернего элемента некорректные границы")
            raw_child["bbox_pct"] = child_box
            raw_child["source_index"] = next_child
            raw_child["id"] = next_child
            raw_child.setdefault("kind", "door")
            raw_child.setdefault("zone", payload.get("zone") or "lower")
            raw_child["origin"] = "confirmed"
            next_child += 1
            children.append(raw_child)
        carcasses.append({
            "id": new_id,
            "zone": str(payload.get("zone") or "lower"),
            "type": str(payload.get("type") or "lower_base"),
            "bbox_pct": box,
            "children": children,
            "origin": "confirmed",
            "confirmed": True,
            "notes": ["корпус добавлен менеджером"],
            "explicit": True,
        })
        result["next_child_id"] = next_child
    elif action == "edit_child":
        carcass_id = str(
            payload.get("carcass_id") or payload.get("id") or ""
        )
        _index, target = _find_carcass(result, carcass_id)
        child_id = payload.get("child_id") or payload.get("target_child_id")
        child = None
        for item in target.get("children") or []:
            if str(item.get("source_index") or item.get("id")) == str(child_id):
                child = item
                break
        if child is None:
            raise ValueError(f"фасад {child_id} не найден в корпусе {carcass_id}")
        changes = (
            payload.get("changes")
            if isinstance(payload.get("changes"), dict)
            else payload
        )
        if "bbox_pct" in changes or "bbox" in changes:
            box = _bbox(changes.get("bbox_pct") or changes.get("bbox"))
            if box is None:
                raise ValueError("некорректные границы фасада")
            child["bbox_pct"] = box
        if "kind" in changes:
            kind = str(changes.get("kind") or "").strip().lower()
            if kind not in {
                "door", "glass", "drawer", "niche", "appliance", "panel",
            }:
                raise ValueError("неизвестный вид фасада")
            child["kind"] = kind
        if "drawer_count" in changes:
            try:
                count = int(changes.get("drawer_count") or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError("drawer_count должен быть числом") from exc
            child["drawer_count"] = max(0, count)
        if "opening" in changes:
            child["opening"] = changes.get("opening")
        if "is_glass" in changes:
            child["is_glass"] = bool(changes.get("is_glass"))
        # Ручное изменение геометрии/вида — подтверждённый менеджером элемент.
        child["origin"] = "confirmed"
        result["last_edit"] = {
            "action": action,
            "carcass_id": carcass_id,
            "child_id": child_id,
        }
        _drop_crop_results(result, carcass_id)
    elif action == "edit_carcass":
        carcass_id = str(payload.get("id") or payload.get("carcass_id") or "")
        _index, target = _find_carcass(result, carcass_id)
        if "bbox_pct" in payload or "bbox" in payload:
            box = _bbox(payload.get("bbox_pct") or payload.get("bbox"))
            if box is None:
                raise ValueError("некорректные границы корпуса")
            target["bbox_pct"] = box
        if payload.get("zone") in {"lower", "upper", "penal"}:
            target["zone"] = payload["zone"]
        if payload.get("type"):
            target["type"] = str(payload["type"])
        if payload.get("notes"):
            target.setdefault("notes", []).append(str(payload["notes"]))
        target["origin"] = "confirmed"
        target["confirmed"] = True
        _drop_crop_results(result, carcass_id)
    elif action == "confirm":
        ids = payload.get("ids")
        if not isinstance(ids, list):
            ids = [payload.get("id") or payload.get("carcass_id")]
        ids = [str(value) for value in ids if value]
        if not ids:
            raise ValueError("не указан корпус для подтверждения")
        confirm_children = bool(payload.get("confirm_children", False))
        for carcass_id in ids:
            _index, target = _find_carcass(result, carcass_id)
            target["origin"] = "confirmed"
            target["confirmed"] = True
            if confirm_children:
                for child in target.get("children") or []:
                    child["origin"] = "confirmed"
    else:
        raise ValueError(
            "неизвестное действие: ожидается merge/split/delete/add/"
            "edit_child/edit_carcass/confirm"
        )
    # Ручные правки модулей не теряются от точечного изменения корпуса/фасада;
    # структурные операции (merge/split/delete/add) требуют пересборки.
    if action in {"merge", "split", "delete", "add"}:
        result["modules_edited"] = False
    return result


def provenance_summary(modules: list[dict[str, Any]]) -> dict[str, Any]:
    """Сводка происхождения элементов для ответа Web."""
    from app.services.recognition_replay import _provenance_summary

    return _provenance_summary(modules)


def update_children_from_merged(
    state: dict[str, Any],
    merged: dict[str, Any],
    carcass_ids: list[str],
) -> list[str]:
    """Обновить содержимое выбранных корпусов результатами второго прохода.

    Исходные ID наблюдений сохраняются; новые элементы второго прохода
    получают следующие свободные ID. Возвращает список обновлённых корпусов.
    """
    updated: list[str] = []
    next_child = int(state.get("next_child_id") or 1)
    by_carcass: dict[str, list[dict[str, Any]]] = {}
    for item in merged.get("facades") or []:
        if not isinstance(item, dict):
            continue
        carcass_id = str(item.get("carcass_id") or "")
        if carcass_id:
            by_carcass.setdefault(carcass_id, []).append(item)
    existing_ids: set[int] = set()
    for carcass in state.get("carcasses") or []:
        for child in carcass.get("children") or []:
            try:
                existing_ids.add(int(child.get("source_index") or child.get("id")))
            except (TypeError, ValueError):
                continue
    for carcass_id in carcass_ids:
        index, _target = _find_carcass(state, carcass_id)
        carcasses = state.get("carcasses") or []
        target = carcasses[index]
        existing_children = list(target.get("children") or [])
        confirmed_children = [
            copy.deepcopy(child)
            for child in existing_children
            if str(child.get("origin") or "recognized") == "confirmed"
        ]
        confirmed_ids: set[int] = set()
        for child in confirmed_children:
            try:
                confirmed_ids.add(
                    int(child.get("source_index") or child.get("id"))
                )
            except (TypeError, ValueError):
                continue
        raw_children = by_carcass.get(carcass_id)
        if raw_children is None:
            continue
        children: list[dict[str, Any]] = list(confirmed_children)
        for item in raw_children:
            source_index = item.get("source_index")
            if source_index is None:
                source_index = item.get("id")
            try:
                numeric = int(source_index)
            except (TypeError, ValueError):
                numeric = None
            if numeric is not None and numeric in confirmed_ids:
                # Ручная правка фасада не перетирается повторным проходом.
                continue
            if numeric is None or numeric <= 0 or numeric not in existing_ids:
                while next_child in existing_ids:
                    next_child += 1
                numeric = next_child
                next_child += 1
                existing_ids.add(numeric)
            child = _child_from_raw_facade(item, numeric)
            if child is not None:
                child["source_index"] = numeric
                child["id"] = numeric
                children.append(child)
        if children or raw_children is not None:
            carcasses[index]["children"] = children
            origins = {child["origin"] for child in children}
            if carcasses[index].get("confirmed") or (
                origins == {"confirmed"}
            ):
                carcasses[index]["origin"] = "confirmed"
            elif "proposed" in origins or any(c["synthetic"] for c in children):
                carcasses[index]["origin"] = "proposed"
            updated.append(carcass_id)
    state["next_child_id"] = next_child
    return updated


__all__ = [
    "WORKBENCH_VERSION",
    "apply_edit",
    "build_workbench_state",
    "provenance_summary",
    "state_to_raw",
]
