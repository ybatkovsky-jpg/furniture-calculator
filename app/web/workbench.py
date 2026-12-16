"""Web-сценарий «распознавание → корпуса → уточнение → три варианта».

Маршруты работают с существующей трассой распознавания (`run_id`):
менеджер видит исходное изображение, корпуса и их содержимое, может
уточнить только выбранные корпуса вторым проходом, подтвердить размеры,
исправить состав и получить три варианта стоимости тем же расчётом, что
и `/sales`.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.config import settings
from app.services.recognition_budget import (
    RecognitionBudgetError,
)
from app.services.recognition_budget import (
    complete as complete_budget,
)
from app.services.recognition_budget import (
    reserve as reserve_budget,
)
from app.services.recognition_cache import module_to_dict
from app.services.recognition_diagnostics import (
    list_runs,
    run_directory,
)
from app.services.recognition_geometry import (
    apply_geometry_to_state,
    detect_raster_geometry,
    detect_vector_geometry,
)
from app.services.recognition_handoff import (
    recognition_modules_to_sales_rows,
)
from app.services.recognition_replay import (
    load_saved_observation,
    reprocess_observation,
)
from app.services.recognition_two_level import (
    make_single_request_crop_analyzer,
    run_two_level,
)
from app.services.recognition_workbench import (
    apply_edit,
    build_workbench_state,
    provenance_summary,
    state_to_raw,
    update_children_from_merged,
)
from app.services.sales_manual_order import estimate_manual_order
from app.web.auth import require_manager

logger = logging.getLogger(__name__)

router = APIRouter()

ROOM_BY_ZONE = (
    ("кух", "kitchen"),
    ("гардероб", "wardrobe"),
    ("шкаф", "wardrobe"),
    ("ванн", "bathroom"),
    ("сануз", "bathroom"),
    ("кабинет", "storage"),
)


def _web_server():
    # Ленивый импорт: server.py импортирует этот роутер при старте.
    from app.web import server

    return server


def _state_path(directory) -> Any:
    return directory / "files" / "workbench_state.json"


def _budget_context(trace: dict[str, Any], directory):
    """Каталог, область и лимит платных запросов для проекта/запуска."""
    project_id = str(trace.get("project_id") or "").strip()
    if project_id:
        projects_dir = Path(str(_web_server().PROJECTS_DIR))
        project_dir = projects_dir / project_id
        if project_dir.is_dir():
            return (
                project_dir,
                f"project:{project_id}",
                int(settings.recognition_paid_requests_limit),
            )
    return (
        Path(directory),
        f"run:{trace.get('run_id') or ''}",
        int(settings.recognition_refine_requests_limit),
    )


def _save_state(path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    tmp.replace(path)


def _load_context(request: Request, run_id: str):
    manager, trace = _web_server()._trace_for_manager(request, run_id)
    directory = run_directory(run_id)
    if directory is None:
        raise HTTPException(404, "Трасса распознавания не найдена")
    path = _state_path(directory)
    state: dict[str, Any] | None = None
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("carcasses"), list):
                state = loaded
        except (OSError, ValueError) as exc:
            logger.warning("Состояние рабочего стола не прочитано: %s", exc)
    if state is None:
        raw = load_saved_observation(directory)
        if raw is None:
            raise HTTPException(
                400, "В трассе нет сохранённых наблюдений для рабочего стола"
            )
        state = build_workbench_state(
            raw, zone_type=str(trace.get("zone_type") or "") or None
        )
        _save_state(path, state)
    return manager, trace, directory, state, path


def _source_image(directory, trace: dict[str, Any]):
    candidate = directory / "files" / "source_page.png"
    if candidate.is_file():
        return candidate
    for image in trace.get("images") or []:
        if image.get("role") == "source_page" and image.get("name"):
            path = directory / str(image["name"])
            if path.is_file():
                return path
    source = trace.get("source")
    if isinstance(source, dict) and source.get("path"):
        path = source["path"]
        try:
            from pathlib import Path

            source_path = Path(str(path))
            if source_path.is_file():
                return source_path
        except OSError:
            pass
    return None


def _image_size(trace: dict[str, Any]) -> list[int]:
    for image in trace.get("images") or []:
        if image.get("width_px") and image.get("height_px"):
            return [int(image["width_px"]), int(image["height_px"])]
    return []


def _dimensions_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    source = {
        **payload,
        **(payload.get("overall") if isinstance(payload.get("overall"), dict) else {}),
    }

    def positive(value: Any, label: str) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise HTTPException(400, f"{label}: ожидается число")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, f"{label}: ожидается число") from exc
        if not (0 < number < 100000):
            raise HTTPException(400, f"{label}: недопустимый размер")
        return number

    def first(keys: tuple[str, ...]) -> float | None:
        for key in keys:
            if source.get(key) is not None:
                return positive(source.get(key), key)
        return None

    widths = payload.get("row_widths")
    heights = payload.get("row_heights")
    row_widths: dict[str, float] = {}
    row_heights: dict[str, float] = {}
    for row in ("lower", "upper", "penal"):
        width = source.get(f"{row}_width_mm")
        if width is None and isinstance(widths, dict):
            width = widths.get(row)
        width = positive(width, f"{row}_width_mm")
        if width is not None:
            row_widths[row] = width
        height = source.get(f"{row}_height_mm")
        if height is None and isinstance(heights, dict):
            height = heights.get(row)
        height = positive(height, f"{row}_height_mm")
        if height is not None:
            row_heights[row] = height
    return {
        "width_mm": first(("width_mm", "width", "total_width_mm")),
        "height_mm": first(("height_mm", "height", "total_height_mm")),
        "depth_mm": first(("depth_mm", "depth")),
        "row_widths_mm": row_widths,
        "row_heights_mm": row_heights,
    }


def _reconstruction(
    state: dict[str, Any],
    dimensions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dims = dimensions if dimensions is not None else state.get("dimensions") or {}
    raw = state_to_raw(state)
    try:
        return reprocess_observation(
            raw,
            width_mm=dims.get("width_mm"),
            height_mm=dims.get("height_mm"),
            depth_mm=dims.get("depth_mm"),
            row_widths=dims.get("row_widths_mm"),
            row_heights=dims.get("row_heights_mm"),
            zone_type=state.get("zone_type"),
        )
    except Exception as exc:  # noqa: BLE001 — состояние должно оставаться доступным
        logger.warning("Пересборка рабочего стола не удалась: %s", exc)
        return {
            "status": "error",
            "modules": [],
            "sales_rows": [],
            "objects": [],
            "provenance": provenance_summary([]),
            "unresolved": [f"reconstruction_error: {exc}"],
            "warnings": [],
        }


def _state_response(
    run_id: str,
    trace: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    reconstruction = _reconstruction(state)
    modules = (
        state.get("modules")
        if state.get("modules_edited")
        else reconstruction.get("modules") or []
    )
    return {
        "ok": True,
        "run_id": run_id,
        "zone_type": state.get("zone_type"),
        "image_url": f"/recognition-diagnostics/runs/{run_id}/files/source_page.png",
        "image_size": _image_size(trace),
        "carcasses": state.get("carcasses") or [],
        "dimensions": state.get("dimensions") or {},
        "confirmed_dimensions": bool(state.get("confirmed_dimensions")),
        "confirmed_by": state.get("confirmed_by"),
        "modules": [module_to_dict(module) for module in modules],
        "modules_edited": bool(state.get("modules_edited")),
        "reconstruction": reconstruction,
        "provenance": reconstruction.get("provenance")
        or provenance_summary(modules),
        "refinement": {
            "saved_ids": sorted(
                (state.get("refinement") or {}).get("crop_results", {}).keys()
            ),
            "requests": (state.get("refinement") or {}).get("requests", 0),
            "total_tokens": (state.get("refinement") or {}).get("total_tokens", 0),
            "cost": (state.get("refinement") or {}).get("cost"),
            "last": (state.get("refinement") or {}).get("last"),
        },
        "geometry": state.get("geometry"),
        "observation_accounting": state.get("observation_accounting"),
    }


@router.get("/recognition-workbench", response_class=HTMLResponse)
async def recognition_workbench_page() -> HTMLResponse:
    return HTMLResponse(WORKBENCH_HTML)


@router.get("/api/recognition-workbench/runs")
async def recognition_workbench_runs(request: Request) -> JSONResponse:
    manager = require_manager(request)
    server = _web_server()
    runs = [
        run for run in list_runs()
        if server._can_view_trace(manager, run)
    ]
    return JSONResponse({"runs": runs})


@router.get("/api/recognition-workbench/runs/{run_id}")
async def recognition_workbench_state(run_id: str, request: Request) -> JSONResponse:
    _manager, trace, _directory, state, _path = _load_context(request, run_id)
    return JSONResponse(_state_response(run_id, trace, state))


@router.post("/api/recognition-workbench/runs/{run_id}/edit")
async def recognition_workbench_edit(
    run_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    manager, trace, _directory, state, path = _load_context(request, run_id)
    payload = dict(payload or {})
    payload.setdefault("manager", manager.id)
    try:
        state = apply_edit(state, payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    _save_state(path, state)
    return JSONResponse(_state_response(run_id, trace, state))


@router.post("/api/recognition-workbench/runs/{run_id}/dimensions")
async def recognition_workbench_dimensions(
    run_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    manager, trace, _directory, state, path = _load_context(request, run_id)
    dimensions = _dimensions_from_payload(dict(payload or {}))
    state["dimensions"] = dimensions
    state["confirmed_dimensions"] = True
    state["confirmed_by"] = manager.id
    state["modules_edited"] = False
    _save_state(path, state)
    response = _state_response(run_id, trace, state)
    response["confirmed_dimensions"] = bool(
        (response.get("reconstruction") or {}).get("status") == "ready"
    )
    if not response["confirmed_dimensions"]:
        state["confirmed_dimensions"] = False
        _save_state(path, state)
        response["confirmed_by"] = None
    return JSONResponse(response)


@router.post("/api/recognition-workbench/runs/{run_id}/refine")
async def recognition_workbench_refine(
    run_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    manager, trace, directory, state, path = _load_context(request, run_id)
    ids = [str(carcass.get("id")) for carcass in state.get("carcasses") or []]
    requested = payload.get("carcass_ids") or payload.get("ids")
    if not isinstance(requested, list) or not requested:
        raise HTTPException(400, "укажите carcass_ids для уточнения")
    selected = [str(value) for value in requested]
    unknown = [value for value in selected if value not in ids]
    if unknown:
        raise HTTPException(400, f"неизвестные корпуса: {unknown}")
    image_path = _source_image(directory, trace)
    if image_path is None:
        raise HTTPException(400, "исходное изображение трассы не найдено")
    refinement = state.setdefault("refinement", {})
    saved = refinement.get("crop_results") if isinstance(
        refinement.get("crop_results"), dict
    ) else {}
    existing_by_group: dict[int, dict[str, Any]] = {}
    for group_index, carcass_id in enumerate(ids):
        parsed = saved.get(carcass_id)
        if isinstance(parsed, dict):
            existing_by_group[group_index] = parsed
    use_model = bool(payload.get("use_model", False)) and not bool(
        payload.get("saved_only", False)
    )
    force = bool(payload.get("force", False))
    to_call = (
        [
            carcass_id for carcass_id in selected
            if force or carcass_id not in saved
        ]
        if use_model else []
    )
    reservation: dict[str, Any] | None = None
    if to_call:
        base_dir, scope, limit = _budget_context(trace, directory)
        try:
            reservation = reserve_budget(
                base_dir,
                scope,
                f"refine:{run_id}:{','.join(sorted(selected))}:"
                f"{','.join(sorted(to_call))}",
                limit=limit,
                units=len(to_call),
                block_completed=not force,
                metadata={
                    "kind": "refine",
                    "run_id": run_id,
                    "carcass_ids": sorted(selected),
                    "manager": manager.id,
                },
            )
        except RecognitionBudgetError as exc:
            raise HTTPException(exc.status_code, str(exc)) from exc
    analyzer = None
    if use_model and to_call:
        try:
            analyzer, _client = make_single_request_crop_analyzer(
                provider=payload.get("provider"),
                model=payload.get("model"),
            )
        except Exception as exc:
            if reservation is not None:
                complete_budget(reservation, success=False, requests=0)
            raise HTTPException(
                503, f"vision-модель для второго прохода недоступна: {exc}"
            ) from exc
    raw = state_to_raw(state)
    work_dir = directory / "files" / "two_level"
    try:
        result = await run_two_level(
            image_path,
            raw,
            crop_analyzer=analyzer,
            work_dir=work_dir,
            only_ids=selected,
            existing_results=existing_by_group,
            reuse_existing=not use_model or not force,
            carcass_ids=ids,
        )
    except Exception as exc:
        if reservation is not None:
            complete_budget(reservation, success=False, requests=0)
        raise HTTPException(502, f"второй проход не выполнен: {exc}") from exc
    if reservation is not None:
        complete_budget(
            reservation,
            success=True,
            requests=int(result.get("requests") or 0),
            tokens=int(result.get("total_tokens") or 0),
            cost=float(result.get("cost") or 0.0),
            trace_id=run_id,
        )
    crop_results: dict[str, Any] = {}
    for key, parsed in (result.get("crop_results") or {}).items():
        try:
            group_index = int(key)
        except (TypeError, ValueError):
            continue
        if 0 <= group_index < len(ids):
            crop_results[ids[group_index]] = parsed
    refinement["crop_results"] = crop_results
    refinement["requests"] = int(refinement.get("requests") or 0) + int(
        result.get("requests") or 0
    )
    refinement["total_tokens"] = int(refinement.get("total_tokens") or 0) + int(
        result.get("total_tokens") or 0
    )
    if result.get("cost") is not None:
        refinement["cost"] = float(refinement.get("cost") or 0.0) + float(
            result["cost"]
        )
    refinement["last"] = {
        "carcass_ids": selected,
        "requests": int(result.get("requests") or 0),
        "total_tokens": int(result.get("total_tokens") or 0),
        "cost": result.get("cost"),
        "status": result.get("status"),
        "manager": manager.id,
        "force": force,
        "to_call": to_call,
    }
    update_children_from_merged(
        state, result.get("raw_observation") or {}, selected
    )
    # Ручные правки модулей сохраняются при повторном уточнении корпуса.
    _save_state(path, state)
    return JSONResponse(_state_response(run_id, trace, state))


@router.post("/api/recognition-workbench/runs/{run_id}/geometry")
async def recognition_workbench_geometry(
    run_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    """Найти геометрию OpenCV/PDF и добавить только предложения proposed."""
    manager, trace, directory, state, path = _load_context(request, run_id)
    geometry: dict[str, Any] | None = None
    source_document = trace.get("source_document")
    if (
        isinstance(source_document, dict)
        and str(source_document.get("name") or "").lower().endswith(".pdf")
        and source_document.get("file")
    ):
        pdf_path = directory / str(source_document["file"])
        if pdf_path.is_file():
            try:
                geometry = await asyncio.to_thread(
                    detect_vector_geometry,
                    pdf_path,
                    int(trace.get("page_index") or 0),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Векторная геометрия PDF не извлечена: %s", exc)
    if geometry is None:
        image_path = _source_image(directory, trace)
        if image_path is None:
            raise HTTPException(400, "исходное изображение трассы не найдено")
        try:
            geometry = await asyncio.to_thread(
                detect_raster_geometry, image_path
            )
        except Exception as exc:
            raise HTTPException(
                502, f"геометрический анализ не выполнен: {exc}"
            ) from exc
    add_proposals = bool(payload.get("add_proposals", True))
    added: list[dict[str, Any]] = []
    matched = 0
    if add_proposals:
        applied = apply_geometry_to_state(state, geometry)
        state = applied["state"]
        added = applied.get("added") or []
        matched = int(applied.get("matched") or 0)
    else:
        state["geometry"] = {
            "kind": geometry.get("kind"),
            "method": geometry.get("method"),
            "geometry_boxes": len(geometry.get("boxes") or []),
            "matched": 0,
            "proposed": 0,
            "line_counts": geometry.get("line_counts") or {},
            "dimension_chains": len(geometry.get("dimension_chains") or []),
            "caution": geometry.get("caution"),
        }
    state["geometry_last"] = {
        "manager": manager.id,
        "kind": geometry.get("kind"),
        "method": geometry.get("method"),
        "matched": matched,
        "added": len(added),
        "add_proposals": add_proposals,
    }
    _save_state(path, state)
    response = _state_response(run_id, trace, state)
    response["geometry_details"] = {
        "kind": geometry.get("kind"),
        "method": geometry.get("method"),
        "line_counts": geometry.get("line_counts") or {},
        "dimension_chains": geometry.get("dimension_chains") or [],
        "boxes": len(geometry.get("boxes") or []),
        "matched": matched,
        "added": len(added),
        "caution": geometry.get("caution"),
    }
    return JSONResponse(response)


@router.post("/api/recognition-workbench/runs/{run_id}/modules")
async def recognition_workbench_modules(
    run_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    manager, trace, _directory, state, path = _load_context(request, run_id)
    modules = payload.get("modules")
    if not isinstance(modules, list):
        raise HTTPException(400, "modules должен быть списком")
    current = state.get("modules") if state.get("modules_edited") else (
        _reconstruction(state).get("modules") or []
    )
    saved: list[dict[str, Any]] = []
    for index, module in enumerate(modules):
        if not isinstance(module, dict):
            raise HTTPException(400, "модуль должен быть объектом")
        item = copy.deepcopy(module)
        previous = current[index] if index < len(current) else {}
        before = json.dumps(
            {k: v for k, v in previous.items() if k != "origin"},
            sort_keys=True, ensure_ascii=False, default=str,
        )
        after = json.dumps(
            {k: v for k, v in item.items() if k != "origin"},
            sort_keys=True, ensure_ascii=False, default=str,
        )
        if before != after:
            item["origin"] = "confirmed"
        else:
            item.setdefault("origin", previous.get("origin") or "recognized")
        saved.append(item)
    state["modules"] = saved
    state["modules_edited"] = True
    state["confirmed_by"] = manager.id
    _save_state(path, state)
    return JSONResponse(_state_response(run_id, trace, state))


def _room_type(current: str | None) -> str:
    text = str(current or "").strip().lower()
    for token, room in ROOM_BY_ZONE:
        if token in text:
            return room
    return "kitchen"


def _sales_rows_from_modules(modules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = recognition_modules_to_sales_rows(modules)
    for module, row in zip(modules, rows, strict=False):
        facades = module.get("facades") if isinstance(module.get("facades"), dict) else {}
        drawers = module.get("drawers") if isinstance(module.get("drawers"), dict) else {}
        try:
            doors = max(0, int(facades.get("count") or 0))
        except (TypeError, ValueError):
            doors = 0
        try:
            drawer_count = max(0, int(drawers.get("count") or 0))
        except (TypeError, ValueError):
            drawer_count = 0
        if row.get("doors") != doors or row.get("drawers") != drawer_count:
            # Явные fronts устарели после правки количества — не подменяем
            # их молча, а передаём агрегированные двери/ящики.
            row.pop("fronts", None)
            row["doors"] = doors
            row["drawers"] = drawer_count
        if module.get("drawer_stack_height") is not None:
            row["drawer_stack_height"] = module["drawer_stack_height"]
        if module.get("sales_explicit_shelves") is True:
            shelve = module.get("shelves")
            if isinstance(shelve, int) and not isinstance(shelve, bool) and shelve >= 0:
                row["shelves"] = shelve
        else:
            row.pop("shelves", None)
        if module.get("handle_mode"):
            row["handle_mode"] = module["handle_mode"]
        if module.get("door_system"):
            row["door_system"] = module["door_system"]
        # Явные типы, которых нет в агрегированном handoff, сохраняем.
        if module.get("type") in {
            "upper_glass", "open", "drawer_base", "lower_sink",
            "lower_oven", "corner",
        }:
            row["type"] = module["type"]
    return rows


@router.post("/api/recognition-workbench/runs/{run_id}/calculate")
async def recognition_workbench_calculate(
    run_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    manager, _trace, _directory, state, path = _load_context(request, run_id)
    if isinstance(payload.get("modules"), list):
        # Передали свежий состав из редактора — сначала сохраняем.
        await recognition_workbench_modules(run_id, request, payload)
        _manager, _trace, _directory, state, path = _load_context(request, run_id)
    modules = state.get("modules") if state.get("modules_edited") else (
        _reconstruction(state).get("modules") or []
    )
    if not modules:
        raise HTTPException(400, "нет корпусов для расчёта: подтвердите размеры")
    rows = _sales_rows_from_modules(modules)
    room_type = str(payload.get("room_type") or _room_type(state.get("zone_type")))
    material = str(payload.get("material") or "lamarty_evogloss")
    try:
        result = estimate_manual_order({
            "room_type": room_type,
            "material": material,
            "special_wishes": payload.get("special_wishes") or "",
            "modules": rows,
        })
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    result["run_id"] = run_id
    result["manager"] = manager.id
    result["sales_rows"] = rows
    state["last_calculation"] = {
        "room_type": room_type,
        "material": material,
        "manager": manager.id,
        "standard_cost_price": (
            result.get("variants", {}).get("standard", {}).get("cost_price")
        ),
    }
    _save_state(path, state)
    return JSONResponse(result)


WORKBENCH_HTML = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Рабочий стол распознавания — ПРО МЕБЕЛЬ</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:"Segoe UI",Arial,sans-serif;background:#eef2f7;color:#172033}
header{background:#172033;color:#fff;padding:12px 20px;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
header h1{font-size:18px;margin:0}header a{color:#bcd3ff;font-size:13px}
main{display:grid;grid-template-columns:300px 1fr 380px;gap:12px;padding:12px;min-height:calc(100vh - 48px)}
.panel{background:#fff;border:1px solid #d6dce6;border-radius:8px;padding:12px;overflow:auto}
.panel h2{font-size:14px;margin:0 0 8px}.muted{color:#60708a;font-size:12px}.err{color:#b42318;white-space:pre-wrap;font-size:12px}
button{font:inherit;padding:6px 10px;border:1px solid #c7d0df;border-radius:6px;background:#fff;cursor:pointer;margin:2px}
button.primary{background:#1f6feb;color:#fff;border-color:#1f6feb}button.danger{color:#b42318}
input,select,textarea{font:inherit;border:1px solid #c7d0df;border-radius:5px;padding:4px 6px}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #e7ebf1;padding:4px;font-size:12px;text-align:left}
input[type=number]{width:64px}
#wrap{overflow:auto;background:#dfe5ef;border-radius:8px;padding:8px;min-height:360px}
#stage{position:relative;display:inline-block;line-height:0;box-shadow:0 4px 18px rgba(20,35,70,.25)}
#page{display:block;max-width:none;user-select:none}
.box{position:absolute;border:2px solid #1f6feb;background:rgba(31,111,235,.06);line-height:1.1;cursor:pointer}
.box.active{outline:3px solid #f79009;outline-offset:1px;z-index:6}
.box.confirmed{border-color:#0f8a6b}.box.proposed{border-style:dashed;border-color:#7c4dff}
.box .tag{position:absolute;left:-2px;top:-18px;font-size:11px;background:#1f6feb;color:#fff;padding:1px 4px;border-radius:3px;white-space:nowrap}
.child{position:absolute;border:1px solid #f79009;background:rgba(247,144,9,.12);pointer-events:none}
.child.drawer{border-color:#7c4dff;background:rgba(124,77,255,.12)}
.child.glass{border-color:#0f8a6b;background:rgba(15,138,107,.12)}
.carcass{border:1px solid #d6dce6;border-radius:6px;padding:6px;margin-bottom:6px;font-size:12px}
.carcass.active{border-color:#f79009;background:#fff8ee}
.badge{display:inline-block;font-size:10px;padding:1px 5px;border-radius:8px;background:#eef2f8;margin-left:4px}
.badge.confirmed{background:#e6f5ee;color:#0f6b4e}.badge.proposed{background:#f0eaff;color:#5b3bb5}
.childline{display:flex;justify-content:space-between;gap:6px;padding:2px 0;border-bottom:1px dashed #eef2f7}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.card{border:1px solid #d6dce6;border-radius:8px;padding:8px;margin-top:8px}
.card h3{margin:0 0 4px;font-size:13px}
</style>
</head>
<body>
<header>
  <h1>Рабочий стол распознавания</h1>
  <a href="/">Загрузка проекта</a><a href="/recognition-diagnostics">Диагностика</a><a href="/sales">Ручной калькулятор</a>
</header>
<main>
  <section class="panel">
    <h2>1. Проект / лист</h2>
    <input id="upload" type="file" accept=".jpg,.jpeg,.png,.webp,.bmp,.pdf,.sto,.txt">
    <button id="uploadBtn" class="primary">Загрузить и распознать</button>
    <div id="uploadStatus" class="muted"></div>
    <div id="uploadError" class="err"></div>
    <h2 style="margin-top:14px">Запуски</h2>
    <div id="runs" class="muted">Загрузка…</div>
  </section>
  <section class="panel">
    <h2>2. Визуальная разметка корпусов и содержимого</h2>
    <div id="runBar" class="muted">Выберите запуск.</div>
    <div id="wrap"><div id="stage"><img id="page" alt="исходное изображение"><div id="boxes"></div></div></div>
  </section>
  <section class="panel">
    <h2>3. Корпуса и содержимое</h2>
    <div id="carcasses" class="muted">Нет данных.</div>
    <div style="margin-top:8px">
      <label class="muted"><input type="checkbox" id="useModel"> уточнять моделью (иначе только сохранённые ответы)</label><br>
      <button id="refineBtn">Уточнить выбранные корпуса</button>
      <button id="mergeBtn">Объединить выбранные</button>
      <button id="geometryBtn">Найти геометрию (OpenCV / PDF)</button>
    </div>
    <div class="grid3" style="margin-top:6px">
      <input id="newX" type="number" placeholder="X %" value="0">
      <input id="newY" type="number" placeholder="Y %" value="0">
      <input id="newW" type="number" placeholder="Ш %" value="20">
      <input id="newH" type="number" placeholder="В %" value="20">
      <select id="newZone"><option value="lower">lower</option><option value="upper">upper</option><option value="penal">penal</option></select>
      <button id="addBtn">Добавить корпус</button>
    </div>
    <div class="muted">Активный корпус: <span id="activeName">—</span></div>
    <button id="splitBtn">Разделить активный пополам</button>
    <button id="deleteBtn" class="danger">Удалить активный</button>
    <div id="editError" class="err"></div>

    <h2 style="margin-top:14px">4. Подтверждение размеров</h2>
    <div class="grid3">
      <label class="muted">Ш, мм<br><input id="dimW" type="number" style="width:100%"></label>
      <label class="muted">В, мм<br><input id="dimH" type="number" style="width:100%"></label>
      <label class="muted">Г, мм<br><input id="dimD" type="number" style="width:100%"></label>
      <label class="muted">Ш нижн.<br><input id="dimLW" type="number" style="width:100%"></label>
      <label class="muted">Ш верх.<br><input id="dimUW" type="number" style="width:100%"></label>
      <label class="muted">Ш пенал.<br><input id="dimPW" type="number" style="width:100%"></label>
      <label class="muted">В нижн.<br><input id="dimLH" type="number" style="width:100%"></label>
      <label class="muted">В верх.<br><input id="dimUH" type="number" style="width:100%"></label>
      <label class="muted">В пенал.<br><input id="dimPH" type="number" style="width:100%"></label>
    </div>
    <button id="dimBtn" class="primary">Подтвердить размеры и пересобрать</button>
    <div id="dimStatus" class="muted"></div>

    <h2 style="margin-top:14px">5. Редактирование и три варианта</h2>
    <div id="modules"></div>
    <button id="saveModules">Сохранить правки</button>
    <button id="calcBtn" class="primary">Рассчитать 3 варианта</button>
    <div id="calcError" class="err"></div>
    <div id="variants"></div>
  </section>
</main>
<script>
let runs=[],current=null,state=null,activeId=null,selected=new Set(),zoom=1;
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=v=>Number(v||0).toLocaleString('ru-RU');
async function api(url,options){
  const response=await fetch(url,options);
  let data=null;try{data=await response.json()}catch(err){}
  if(!response.ok)throw new Error((data&&data.detail)||('HTTP '+response.status));
  return data;
}
async function loadRuns(){
  try{
    const data=await api('/api/recognition-workbench/runs');
    runs=data.runs||[];
    $('runs').innerHTML=runs.map(r=>`<button class="runBtn" data-id="${esc(r.run_id)}">${esc(r.run_id)}<br><span class="muted">${esc(r.source||'')} · модулей ${r.final_modules??0}</span></button>`).join('')||'Запусков пока нет.';
    document.querySelectorAll('.runBtn').forEach(b=>b.onclick=()=>loadRun(b.dataset.id));
  }catch(err){$('runs').textContent='Ошибка: '+err.message}
}
async function loadRun(runId){
  try{
    state=await api('/api/recognition-workbench/runs/'+encodeURIComponent(runId));
    current=runId;activeId=null;selected=new Set();
    $('runBar').textContent='Запуск '+runId+' · корпусов '+state.carcasses.length+' · '+(state.zone_type||'');
    $('page').onload=draw;
    $('page').src=state.image_url+'?t='+Date.now();
    fillDimensions();renderCarcasses();renderModules();renderVariants(null);
    $('editError').textContent='';$('calcError').textContent='';
  }catch(err){$('runBar').textContent='Ошибка: '+err.message}
}
function draw(){
  const img=$('page');
  const layer=$('boxes');layer.innerHTML='';
  layer.style.position='absolute';layer.style.inset='0';
  for(const carcass of state.carcasses){
    const b=carcass.bbox_pct||{};
    const div=document.createElement('div');
    div.className='box '+esc(carcass.origin||'recognized')+(carcass.id===activeId?' active':'');
    div.style.left=(b.x||0)+'%';div.style.top=(b.y||0)+'%';
    div.style.width=(b.w||0)+'%';div.style.height=(b.h||0)+'%';
    div.innerHTML=`<span class="tag">${esc(carcass.id)} · ${esc(carcass.type||'')}</span>`;
    for(const child of carcass.children||[]){
      const cb=child.bbox_pct||{};
      const c=document.createElement('div');
      c.className='child '+esc(child.kind||'');
      c.style.left=((cb.x-(b.x||0))/(b.w||1)*100)+'%';
      c.style.top=((cb.y-(b.y||0))/(b.h||1)*100)+'%';
      c.style.width=((cb.w||0)/(b.w||1)*100)+'%';
      c.style.height=((cb.h||0)/(b.h||1)*100)+'%';
      c.title=child.kind+' #'+(child.source_index??'');
      div.appendChild(c);
    }
    div.onclick=()=>{activeId=carcass.id;renderCarcasses();draw();};
    layer.appendChild(div);
  }
}
function originBadge(o){return `<span class="badge ${esc(o||'recognized')}">${esc(o||'recognized')}</span>`}
function renderCarcasses(){
  if(!state){return}
  $('activeName').textContent=activeId||'—';
  $('carcasses').innerHTML=state.carcasses.map(c=>`
    <div class="carcass ${c.id===activeId?'active':''}" data-id="${esc(c.id)}">
      <label><input type="checkbox" class="pick" data-id="${esc(c.id)}" ${selected.has(c.id)?'checked':''}>
      <b>${esc(c.id)}</b> · ${esc(c.zone)} · ${esc(c.type)} ${originBadge(c.origin)}
      <span class="muted">${Math.round(c.bbox_pct.w)}%×${Math.round(c.bbox_pct.h)}%</span></label>
      <div class="muted">${c.children.map(ch=>`<div class="childline"><span>${esc(ch.kind)} ${ch.drawer_count>1?'×'+ch.drawer_count:''} ${originBadge(ch.origin)}${ch.synthetic?' <span class="badge proposed">synthetic</span>':''}</span><span class="muted">${Math.round(ch.bbox_pct.w)}×${Math.round(ch.bbox_pct.h)}%</span></div>`).join('')||'пусто'}</div>
    </div>`).join('')||'Корпусов нет.';
  document.querySelectorAll('.carcass').forEach(el=>el.onclick=()=>{activeId=el.dataset.id;renderCarcasses();draw();});
  document.querySelectorAll('.pick').forEach(el=>el.onchange=()=>{if(el.checked)selected.add(el.dataset.id);else selected.delete(el.dataset.id);});
}
function fillDimensions(){
  const d=state.dimensions||{};
  const set=(id,v)=>{if(v!==undefined&&v!==null)$(id).value=v};
  set('dimW',d.width_mm);set('dimH',d.height_mm);set('dimD',d.depth_mm);
  set('dimLW',(d.row_widths_mm||{}).lower);set('dimUW',(d.row_widths_mm||{}).upper);set('dimPW',(d.row_widths_mm||{}).penal);
  set('dimLH',(d.row_heights_mm||{}).lower);set('dimUH',(d.row_heights_mm||{}).upper);set('dimPH',(d.row_heights_mm||{}).penal);
  $('dimStatus').textContent=state.confirmed_dimensions?('Размеры подтверждены: '+(state.confirmed_by||'')):'Размеры не подтверждены';
}
function renderModules(){
  const modules=state.modules||[];
  $('modules').innerHTML=modules.map((m,i)=>`
    <table class="mod" data-index="${i}"><tr>
      <td><input class="m-type" value="${esc(m.type||'')}" style="width:86px"></td>
      <td><input class="m-w" type="number" value="${m.width||0}"></td>
      <td><input class="m-h" type="number" value="${m.height||0}"></td>
      <td><input class="m-d" type="number" value="${m.depth||0}"></td>
      <td>${m.facades&&m.facades.count?('дв.'+m.facades.count):''}</td>
      <td>${m.drawers&&m.drawers.count?('ящ.'+m.drawers.count):''}</td>
    </tr></table>`).join('')||'<span class="muted">Корпуса не собраны: подтвердите размеры.</span>';
}
function collectModules(){
  return Array.from(document.querySelectorAll('.mod')).map((table,index)=>{
    const base=JSON.parse(JSON.stringify(state.modules[index]||{}));
    base.type=table.querySelector('.m-type').value;
    base.width=Number(table.querySelector('.m-w').value)||0;
    base.height=Number(table.querySelector('.m-h').value)||0;
    base.depth=Number(table.querySelector('.m-d').value)||0;
    return base;
  });
}
function renderVariants(data){
  if(!data||!data.variants){$('variants').innerHTML='';return}
  $('variants').innerHTML=['standard','premium','vip'].map(key=>{
    const v=data.variants[key];
    return `<div class="card"><h3>${esc(v.label)}</h3>
      <div>Себестоимость: <b>${fmt(v.cost_price)} ₽</b></div>
      <div>Наличные: ${fmt(v.final_cash)} ₽ · безнал: ${fmt(v.final_noncash)} ₽</div>
      <div class="muted">Строк закупки: ${v.lines.length}; missing: ${v.missing_prices.length}; КП: ${v.can_issue_kp?'можно':'не утверждено'}</div>
      <details><summary>Закупочная спецификация</summary><table>${v.lines.map(l=>`<tr><td>${esc(l.name)}</td><td>${l.quantity} ${esc(l.unit)}</td><td>${fmt(l.amount)} ₽</td></tr>`).join('')}</table></details>
    </div>`;
  }).join('');
}
async function post(path,payload){
  return api('/api/recognition-workbench/runs/'+encodeURIComponent(current)+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload||{})});
}
$('uploadBtn').onclick=async()=>{
  const file=$('upload').files[0];if(!file){$('uploadError').textContent='Выберите файл';return}
  $('uploadStatus').textContent='Загрузка…';$('uploadError').textContent='';
  try{
    const form=new FormData();form.append('file',file);
    const imported=await api('/api/projects/import',{method:'POST',body:form});
    $('uploadStatus').textContent='Распознавание…';
    const result=await api('/api/projects/'+encodeURIComponent(imported.project_id)+'/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({page_index:0})});
    const runId=result.diagnostics_run_id;
    if(!runId)throw new Error(result.reason||'трасса не создана');
    $('uploadStatus').textContent='Готово: '+runId;
    await loadRuns();await loadRun(runId);
  }catch(err){$('uploadError').textContent=err.message;$('uploadStatus').textContent=''}
};
$('refineBtn').onclick=async()=>{
  const ids=[...selected];if(!ids.length){$('editError').textContent='Отметьте корпуса для уточнения';return}
  $('editError').textContent='';
  try{
    state=await post('/refine',{carcass_ids:ids,use_model:$('useModel').checked});
    renderCarcasses();draw();renderModules();
    $('editError').textContent='Уточнено: '+ids.join(', ')+' · запросов: '+(state.refinement.last?.requests??0);
  }catch(err){$('editError').textContent=err.message}
};
$('geometryBtn').onclick=async()=>{
  $('editError').textContent='';
  try{
    state=await post('/geometry',{add_proposals:true});
    renderCarcasses();draw();renderModules();
    const details=state.geometry_details||{};
    $('editError').textContent='Геометрия: '+details.kind+', кандидатов '+(details.boxes??0)+
      ', сопоставлено '+(details.matched??0)+', предложено '+(details.added??0)+
      ' (все предложения помечены proposed)';
  }catch(err){$('editError').textContent=err.message}
};
$('mergeBtn').onclick=async()=>{
  const ids=[...selected];if(ids.length<2){$('editError').textContent='Отметьте минимум два корпуса';return}
  try{state=await post('/edit',{action:'merge',ids});selected=new Set();activeId=null;renderCarcasses();draw();renderModules()}catch(err){$('editError').textContent=err.message}
};
$('splitBtn').onclick=async()=>{
  if(!activeId){$('editError').textContent='Выберите корпус';return}
  try{state=await post('/edit',{action:'split',id:activeId});activeId=null;renderCarcasses();draw();renderModules()}catch(err){$('editError').textContent=err.message}
};
$('deleteBtn').onclick=async()=>{
  if(!activeId){$('editError').textContent='Выберите корпус';return}
  try{state=await post('/edit',{action:'delete',id:activeId});activeId=null;renderCarcasses();draw();renderModules()}catch(err){$('editError').textContent=err.message}
};
$('addBtn').onclick=async()=>{
  try{
    state=await post('/edit',{action:'add',bbox_pct:{x:+$('newX').value,y:+$('newY').value,w:+$('newW').value,h:+$('newH').value},zone:$('newZone').value});
    renderCarcasses();draw();renderModules();
  }catch(err){$('editError').textContent=err.message}
};
$('dimBtn').onclick=async()=>{
  const num=id=>{const v=$(id).value;return v===''?undefined:Number(v)};
  const payload={width_mm:num('dimW'),height_mm:num('dimH'),depth_mm:num('dimD'),
    row_widths:{lower:num('dimLW'),upper:num('dimUW'),penal:num('dimPW')},
    row_heights:{lower:num('dimLH'),upper:num('dimUH'),penal:num('dimPH')}};
  try{
    state=await post('/dimensions',payload);
    fillDimensions();renderModules();
    $('dimStatus').textContent=(state.reconstruction.status==='ready'?'Готово: корпусов '+state.reconstruction.modules.length:'Нужно ещё: '+state.reconstruction.unresolved.join(', '));
  }catch(err){$('dimStatus').textContent='Ошибка: '+err.message}
};
$('saveModules').onclick=async()=>{
  try{state=await post('/modules',{modules:collectModules()});renderModules();$('calcError').textContent='Сохранено'}catch(err){$('calcError').textContent=err.message}
};
$('calcBtn').onclick=async()=>{
  $('calcError').textContent='';
  try{
    const data=await post('/calculate',{modules:collectModules()});
    renderVariants(data);
  }catch(err){$('calcError').textContent=err.message}
};
loadRuns();
</script>
</body>
</html>"""


__all__ = ["WORKBENCH_HTML", "router"]
