"""Минимальный stdio MCP-сервер поверх существующего BazisGateway.

Не запускает GUI, не управляет мышью/фокусом. Все операции идут через
файловую очередь C:\\Users\\Public\\BazisGateway.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(os.environ.get("BAZIS_GATEWAY_ROOT", r"C:\Users\Public\BazisGateway"))
MODULE_ROOTS = [Path(r"D:\BazisMebel"), ROOT]
TIMEOUT = float(os.environ.get("BAZIS_JOB_TIMEOUT", "180"))
PROTOCOL = "2024-11-05"
SERVER = {"name": "bazis-gateway", "version": "2.0"}

TOOLS = {
    "bazis_health": "Проверить статус шлюза.",
    "bazis_get_capabilities": "Вернуть подтверждённые/недоступные операции.",
    "bazis_list_modules": "Найти модули .b3d в локальных библиотеках.",
    "bazis_inspect_module": "Загрузить модуль и вернуть панели.",
    "bazis_load_model": "Загрузить .b3d через LoadModel.",
    "bazis_create_project": "Создать проект (NOT_IMPLEMENTED: модальное NewModel).",
    "bazis_insert_module": "Вставить и построить модуль в модели.",
    "bazis_resize_module": "Изменить размеры (UNSUPPORTED: только ElasticResize).",
    "bazis_assemble": "Собрать композицию и сохранить .b3d.",
    "bazis_get_panels": "Получить панели текущей/собранной модели.",
    "bazis_get_edgebanding": "Кромка (UNSUPPORTED: длина не извлекается).",
    "bazis_get_hardware": "Фурнитура (UNSUPPORTED: нет отдельных позиций).",
    "bazis_export_bom": "Полная BOM (NOT_IMPLEMENTED: нужен XML Сметы).",
    "bazis_save_model": "Сохранить модель через build.",
    "bazis_export_3d": "3D-экспорт (NOT_IMPLEMENTED).",
    "bazis_job_status": "Статус задания по id.",
    "bazis_cancel_job": "Отменить задание в inbox.",
}

_ARG = {
    "path": {"type": "string", "description": "Абсолютный путь .b3d"},
    "query": {"type": "string"},
    "limit": {"type": "integer", "minimum": 1, "maximum": 500},
    "job_id": {"type": "string"},
    "modules": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "x": {"type": "number"},
            },
            "required": ["path"],
        },
    },
    "save_to": {"type": "string"},
}
_TOOL_ARGS = {
    "bazis_list_modules": ["query", "limit"],
    "bazis_inspect_module": ["path"],
    "bazis_load_model": ["path"],
    "bazis_insert_module": ["modules", "save_to"],
    "bazis_assemble": ["modules", "save_to"],
    "bazis_save_model": ["modules", "save_to"],
    "bazis_job_status": ["job_id"],
    "bazis_cancel_job": ["job_id"],
    "bazis_export_3d": ["path"],
    "bazis_export_bom": ["path"],
    "bazis_get_panels": ["path"],
    "bazis_get_edgebanding": ["path"],
    "bazis_get_hardware": ["path"],
}

HARDWARE_WORDS = (
    "евровинт", "саморез", "петля", "ручк", "опора", "газлифт",
    "направляющ", "tandembox", "legrabox", "movento",
)
HINGE_COMPONENT_WORDS = ("плечо", "чашка", "ответная", "поворот", "планка")
DRAWER_WORDS = ("ящик", "короб ящика")
MODULE_PREFIXES = ("ШН", "ШП", "МК-")
EDGE_CODE = re.compile(r"K(\d+)x(\d+)", re.IGNORECASE)


def edge_geometry(material: str | None) -> tuple[float | None, float | None]:
    match = EDGE_CODE.search(material or "")
    if not match:
        return None, None
    raw_t, raw_w = match.groups()
    return (int(raw_t) / 10 if len(raw_t) <= 2 else float(raw_t)), float(raw_w)


def tree(path: Path) -> dict:
    if not _allowed(path):
        return {"status": "error", "error": "path not allowed"}
    return submit({"operation": "tree", "path": str(path)})


def extract_panels(result: dict) -> dict:
    panels = []
    profiles = []
    for item in result.get("objects") or []:
        w = float(item.get("w") or 0)
        h = float(item.get("h") or 0)
        t = float(item.get("thickness") or 0)
        material = str(item.get("material") or "")
        non_sheet = any(
            word in material.casefold()
            for word in ("хром", "чёрный", "черный", "металл")
        )
        if t > 0 and w > 0 and h > 0 and not non_sheet:
            panels.append(
                {
                    "name": item.get("name"),
                    "w": w,
                    "h": h,
                    "t": t,
                    "material": material,
                }
            )
        elif non_sheet or t < 0 or "профиль" in str(item.get("name")).casefold():
            profiles.append(
                {"name": item.get("name"), "t": t, "material": material}
            )
    return {
        "status": "success",
        "panel_count": len(panels),
        "profile_count": len(profiles),
        "panels": panels,
        "profiles": profiles,
        "note": "Только листовые материалы; профили отдельно.",
    }


def extract_edges(result: dict) -> dict:
    edges = []
    total = 0.0
    for item in result.get("objects") or []:
        w = float(item.get("w") or 0)
        h = float(item.get("h") or 0)
        t = float(item.get("thickness") or 0)
        if not (t > 0 and w > 0 and h > 0):
            continue
        contour = item.get("contour") or []
        for butt in item.get("butts") or []:
            elem = butt.get("elem")
            length = None
            if isinstance(elem, int) and 0 <= elem < len(contour):
                length = contour[elem].get("len")
            if length:
                total += float(length)
            thickness, width = edge_geometry(butt.get("material"))
            edges.append(
                {
                    "panel": item.get("name"),
                    "material": butt.get("material"),
                    "length_mm": length,
                    "thickness_mm": thickness,
                    "width_mm": width,
                    "sign": butt.get("sign"),
                }
            )
    return {
        "status": "success",
        "edge_count": len(edges),
        "total_m": round(total / 1000, 2),
        "edges": edges,
        "note": "Длина из ObjLength контура; ширина/свес кромки не подтверждены.",
    }


def extract_hardware(result: dict) -> dict:
    found: dict[str, int] = {}
    hinge: dict[str, int] = {}
    drawers: dict[str, int] = {}
    for item in result.get("objects") or []:
        name = str(item.get("name") or "")
        low = name.casefold()
        if name.startswith(MODULE_PREFIXES):
            continue
        if any(word in low for word in HINGE_COMPONENT_WORDS) and "петл" in low:
            hinge[name] = hinge.get(name, 0) + 1
        elif any(word in low for word in DRAWER_WORDS):
            drawers[name] = drawers.get(name, 0) + 1
        elif any(word in low for word in HARDWARE_WORDS):
            found[name] = found.get(name, 0) + 1
    return {
        "status": "success",
        "types": len(found),
        "hardware": found,
        "hinge_components": hinge,
        "drawer_components": drawers,
        "note": "Количество — число объектов; компоненты петель/ящиков не суммированы в фурнитуру.",
    }


def extract_bom(result: dict) -> dict:
    panels = extract_panels(result)
    edges = extract_edges(result)
    hardware = extract_hardware(result)
    profiles = panels["profiles"]
    return {
        "status": "PARTIAL",
        "complete": False,
        "panel_count": panels["panel_count"],
        "profile_count": len(profiles),
        "edge_count": edges["edge_count"],
        "edge_total_m": edges["total_m"],
        "hardware_types": hardware["types"],
        "hinge_components": len(hardware["hinge_components"]),
        "drawer_components": len(hardware["drawer_components"]),
        "reason": "цены и количество фурнитуры не подтверждены",
    }


def _json(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _allowed(path: Path) -> bool:
    try:
        resolved = path.resolve()
        return any(
            resolved == root.resolve() or root.resolve() in resolved.parents
            for root in MODULE_ROOTS
        )
    except OSError:
        return False


def submit(job: dict) -> dict:
    last: dict = {"status": "error"}
    for attempt in (1, 2):
        job_id = uuid.uuid4().hex
        inbox = ROOT / "inbox"
        outbox = ROOT / "outbox"
        inbox.mkdir(exist_ok=True)
        outbox.mkdir(exist_ok=True)
        _write_json(inbox / f"{job_id}.json", {**job, "job_id": job_id})
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            if (outbox / f"{job_id}.json").exists():
                parsed = _read_json(outbox / f"{job_id}.json")
                if parsed is None:
                    time.sleep(0.3)
                    parsed = _read_json(outbox / f"{job_id}.json")
                if parsed is None:
                    last = {"status": "error", "error": "bad_json", "job_id": job_id}
                    break
                if parsed.get("status") == "success":
                    parsed["attempt"] = attempt
                    return parsed
                last = {**parsed, "attempt": attempt}
                if "timeout" not in str(parsed.get("error", "")).casefold():
                    return last
                break
            time.sleep(0.25)
        else:
            last = {"status": "error", "error": f"timeout {TIMEOUT}s", "job_id": job_id}
        if attempt == 1:
            time.sleep(0.5)
    return last


def list_modules(query: str = "", limit: int = 100) -> dict:
    rows = []
    needle = query.casefold().strip()
    for base in MODULE_ROOTS:
        if not base.exists():
            continue
        for path in base.rglob("*.b3d"):
            if needle and needle not in str(path).casefold():
                continue
            rows.append(
                {
                    "id": path.stem,
                    "path": str(path),
                    "bytes": path.stat().st_size,
                }
            )
            if len(rows) >= limit:
                break
        if len(rows) >= limit:
            break
    return {"count": len(rows), "modules": rows}


def tools_call(name: str, args: dict) -> dict:
    if name == "bazis_health":
        status = _read_json(ROOT / "status.json") or {}
        return {"status": "ok" if status else "error", "gateway": status}
    if name == "bazis_get_capabilities":
        return {
            "verified": [
                "load_model", "inspect_module", "insert_module",
                "assemble", "save_model", "get_panels",
            ],
            "partial": ["resize_module", "get_edgebanding", "get_hardware", "export_bom"],
            "unsupported": [
                "create_project", "export_3d",
            ],
            "notes": {
                "resize_module": "ElasticResize масштабирует, не пересчитывает зависимости",
                "export_bom": "нужен штатный XML Спецификации",
            },
        }
    if name == "bazis_list_modules":
        return list_modules(args.get("query", ""), int(args.get("limit", 100)))
    if name == "bazis_inspect_module":
        path = Path(args["path"])
        if not _allowed(path):
            return {"status": "error", "error": "path not allowed"}
        return submit({"operation": "build", "modules": [{"path": str(path), "x": 0}],
                       "save_to": str(ROOT / "output" / "inspect_temp.b3d")})
    if name == "bazis_load_model":
        path = Path(args["path"])
        if not _allowed(path):
            return {"status": "error", "error": "path not allowed"}
        return submit({"operation": "load", "path": str(path)})
    if name in {"bazis_create_project", "bazis_export_3d"}:
        return {"status": "NOT_IMPLEMENTED", "tool": name}
    if name == "bazis_export_bom":
        path_value = args.get("path")
        if not path_value:
            return {"status": "NOT_IMPLEMENTED", "tool": name,
                    "error": "нужен path для дерева"}
        result = tree(Path(str(path_value)))
        if result.get("status") != "success":
            return result
        return extract_bom(result)
    if name in {"bazis_get_edgebanding", "bazis_get_hardware"}:
        path_value = args.get("path")
        if not path_value:
            return {"status": "error", "error": "path required"}
        result = tree(Path(str(path_value)))
        if result.get("status") != "success":
            return result
        return extract_edges(result) if name == "bazis_get_edgebanding" else extract_hardware(result)
    if name == "bazis_resize_module":
        return {
            "status": "UNSUPPORTED",
            "tool": name,
            "reason": "ElasticResize меняет геометрию механически; зависимые детали не пересчитываются",
        }
    if name in {"bazis_insert_module", "bazis_assemble", "bazis_save_model"}:
        modules = args.get("modules") or []
        if not modules:
            return {"status": "error", "error": "modules required"}
        clean = []
        for item in modules:
            path = Path(item["path"])
            if not _allowed(path):
                return {"status": "error", "error": f"path not allowed: {path}"}
            clean.append({"path": str(path), "x": float(item.get("x", 0))})
        save_to = Path(args.get("save_to", ROOT / "output" / f"{uuid.uuid4().hex}.b3d"))
        if not _allowed(save_to):
            return {"status": "error", "error": "save_to not allowed"}
        operation = "build_tree" if name in {"bazis_assemble", "bazis_save_model"} else "build"
        return submit({"operation": operation, "modules": clean, "save_to": str(save_to)})
    if name == "bazis_get_panels":
        path_value = args.get("path")
        if not path_value:
            return {
                "status": "NOT_IMPLEMENTED",
                "error": "нужен path: состояние модели не сохраняется между заданиями",
            }
        result = tree(Path(str(path_value)))
        if result.get("status") != "success":
            return result
        return extract_panels(result)
    if name == "bazis_job_status":
        job_id = str(args.get("job_id", ""))
        for folder in ("outbox", "processing", "inbox", "errors"):
            path = ROOT / folder / f"{job_id}.json"
            if path.exists():
                return {"status": "found", "folder": folder, "result": _read_json(path)}
        return {"status": "not_found", "job_id": job_id}
    if name == "bazis_cancel_job":
        job_id = str(args.get("job_id", ""))
        src = ROOT / "inbox" / f"{job_id}.json"
        if not src.exists():
            return {"status": "not_cancellable", "job_id": job_id}
        src.replace(ROOT / "errors" / f"{job_id}.json")
        return {"status": "cancelled", "job_id": job_id}
    return {"status": "NOT_IMPLEMENTED", "tool": name}


def response(msg_id, result=None, error=None) -> dict:
    payload = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        payload["error"] = {"code": -32601, "message": str(error)}
    else:
        payload["result"] = result
    return payload


def main() -> int:
    ROOT.mkdir(exist_ok=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            print(json.dumps(response(None, error="invalid json")), flush=True)
            continue
        method = msg.get("method")
        msg_id = msg.get("id")
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER,
            }
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": name,
                        "description": desc,
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                key: _ARG[key] for key in _TOOL_ARGS.get(name, [])
                            },
                            "required": [
                                key
                                for key in _TOOL_ARGS.get(name, [])
                                if key in {"path", "job_id", "modules"}
                            ],
                            "additionalProperties": False,
                        },
                    }
                    for name, desc in TOOLS.items()
                ]
            }
        elif method == "tools/call":
            params = msg.get("params") or {}
            name = params.get("name")
            if name not in TOOLS:
                print(json.dumps(response(msg_id, error=f"unknown tool {name}")), flush=True)
                continue
            try:
                payload = tools_call(name, params.get("arguments") or {})
                result = {
                    "content": [{"type": "text", "text": _json(payload)}],
                    "isError": payload.get("status") in {"error", "NOT_IMPLEMENTED", "UNSUPPORTED"},
                }
            except Exception as exc:  # noqa: BLE001
                result = {
                    "content": [{"type": "text", "text": _json({"status": "error", "error": str(exc)})}],
                    "isError": True,
                }
        else:
            print(json.dumps(response(msg_id, error=f"method {method}")), flush=True)
            continue
        print(json.dumps(response(msg_id, result), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
