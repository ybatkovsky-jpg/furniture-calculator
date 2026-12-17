"""Веб-интерфейс для локальной обкатки: чертёж → смета.

Запуск:
    .\\.venv\\Scripts\\python.exe -m uvicorn app.web.server:app --host 127.0.0.1 --port 8000

Только для локального использования: сервер слушает 127.0.0.1, авторизации нет.
Расчёт идёт тем же путём, что у бота и Excel: analyze_page → calculate_full_cost,
документы берут снимок `quote` (quote_from_result), второго счётчика нет.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import shutil
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from PIL import Image
from sqlalchemy import text

from app.config import settings
from app.db.session import AsyncSessionLocal
from app.domain.estimate import PriceCatalog
from app.domain.kp_reference import check_price_corridor
from app.domain.module_schema import (
    MODULE_TYPES,
    ModuleSchemaError,
    module_spec_from_dict,
)
from app.domain.recognition_validation import validate_modules
from app.services.bazis_order_acceptance import (
    acceptance_files,
    acceptance_payload,
)
from app.services.bazis_order_registry import (
    load_registry,
    resolve_snapshot,
)
from app.services.bazis_working_library_db import (
    approve_library_version,
    ensure_library_db,
    load_library_db,
)
from app.services.calc_engine import calculate_full_cost
from app.services.calculation_persist import quote_from_result
from app.services.commercial_terms import conditions as commercial_conditions
from app.services.image_analyzer import GeminiImageAnalyzer
from app.services.importing import (
    ImportedProject,
    ProjectImportError,
    ProjectImportService,
    safe_filename,
)
from app.services.kp_docx import build_kp_docx
from app.services.kp_pdf import build_kp_pdf
from app.services.manager_corrections import (
    corrections_from_structured,
    diff_modules,
)
from app.services.order_calc import (
    OrderProduct,
    calculate_order,
    order_totals_from_snapshot,
)
from app.services.order_export import (
    kp_markdown,
    order_is_balanced,
    write_excel,
)
from app.services.order_store import (
    MissingExpectedVersionError,
    OrderConflictError,
    OrderOwnershipError,
    approve_order,
    backup_database,
    get_approval,
    list_orders,
    list_versions,
    load_order,
    load_version,
    migrate_json,
    save_order,
)
from app.services.price_book import load_price_book_sync, load_price_catalog_sync
from app.services.pricing_policy import PolicyUnavailableError, load_default_policy_sync
from app.services.project_status_store import (
    PROJECT_STATUSES,
    get_project_status,
    is_valid_status,
    set_project_status,
)
from app.services.quote_approval import (
    ApprovalError,
    approved_variants,
    build_approval,
)
from app.services.recognition_budget import (
    RecognitionBudgetError,
)
from app.services.recognition_budget import (
    complete as complete_budget,
)
from app.services.recognition_budget import (
    reserve as reserve_budget,
)
from app.services.recognition_cache import image_key, module_to_dict
from app.services.recognition_diagnostics import (
    RecognitionTrace,
)
from app.services.recognition_diagnostics import (
    list_runs as list_recognition_runs,
)
from app.services.recognition_diagnostics import (
    load_run as load_recognition_run,
)
from app.services.recognition_diagnostics import (
    run_directory as recognition_run_directory,
)
from app.services.recognition_engine import (
    PRIMARY_MODEL,
    analyze_structured,
    to_legacy_modules,
)
from app.services.recognition_handoff import (
    recognition_modules_to_sales_rows,
)
from app.services.recognition_hybrid import refine_prediction
from app.services.recognition_replay import (
    load_saved_observation,
    reprocess_observation,
)
from app.services.recognition_twopass import run_two_pass
from app.services.recognition_view import (
    analyze_view,
    crop_view,
    map_prediction_to_page,
)
from app.services.sales_manual_order import (
    SALES_MANUAL_HTML,
    estimate_manual_order,
    generate_module_rows,
    parse_order_text,
    render_client_kp,
    render_internal_estimate,
)
from app.services.source_estimate import source_panel_estimate
from app.services.template_filler import fill_template_from_quote
from app.services.web_quote_store import load_web_quote, save_web_quote
from app.services.web_quote_versions import (
    list_web_quote_versions,
    save_web_quote_version,
)
from app.web import annotation as annotation_web
from app.web import workbench as workbench_web
from app.web.auth import (
    ManagerIdentity,
    clear_session_response,
    identity_for_token,
    require_manager,
    resolve_manager,
    session_response,
)
from app.web.auth import (
    validate_web_startup as validate_web_auth_startup,
)

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "Таблица для расчетов пустая.xlsx"
DB_PATH = ROOT / "data" / "furniture.db"
OUT_DIR = ROOT / "temp" / "web"
INCOMING_DIR = OUT_DIR / "incoming"
PROJECTS_DIR = (
    Path(settings.projects_dir)
    if Path(settings.projects_dir).is_absolute()
    else ROOT / settings.projects_dir
)

# Снимки расчётов: быстрый кэш процесса + постоянное хранение в web_quotes.
QUOTES: dict[str, dict[str, Any]] = {}


async def _get_quote(quote_id: str) -> dict[str, Any] | None:
    """Кэш → БД. После перезапуска сервера ссылка на Excel/КП остаётся живой."""
    data = QUOTES.get(quote_id)
    if data is not None:
        return data
    loaded = await load_web_quote(quote_id)
    if loaded is not None:
        QUOTES[quote_id] = loaded
    return loaded


def _require_quote_owner(request: Request, data: dict[str, Any]) -> None:
    """STO-05: расчёт доступен только своему менеджеру.

    Старые снимки без owner в dev считаются локальными; в prod такой доступ
    запрещён, пока владелец не будет проставлен.
    """
    manager = require_manager(request)
    owner = str(data.get("owner") or "")
    if owner and owner != manager.id:
        raise HTTPException(403, "Нет доступа к расчёту")
    if not owner and settings.is_production:
        raise HTTPException(403, "Расчёт без владельца: доступ запрещён")


async def _put_quote(quote_id: str, data: dict[str, Any]) -> None:
    QUOTES[quote_id] = data
    # SEC-06: ограниченный кэш. Без него долгоживущий процесс копил снимки
    # всех расчётов; из БД они читаются заново при необходимости.
    limit = max(1, int(settings.web_quotes_cache_limit))
    while len(QUOTES) > limit:
        QUOTES.pop(next(iter(QUOTES)))
    await save_web_quote(quote_id, data)


_RECENT_RECOGNITIONS: dict[str, list[float]] = {}
_ACTIVE_ANALYSES: set[str] = set()


def _check_recognition_rate(request: Request | None) -> None:
    """Простое окно в минуту на клиента: распознавание стоит денег."""
    limit = max(1, int(settings.web_recognition_rate_limit))
    client = "local"
    if request is not None and request.client is not None:
        client = request.client.host or "local"
    now = monotonic()
    bucket = [stamp for stamp in _RECENT_RECOGNITIONS.get(client, []) if now - stamp < 60]
    if len(bucket) >= limit:
        raise HTTPException(
            429,
            f"Слишком много распознаваний: не более {limit} в минуту",
        )
    bucket.append(now)
    _RECENT_RECOGNITIONS[client] = bucket


def _price_catalog_snapshot() -> PriceCatalog:
    """Снимок прайса для сметы; без БД — пустой каталог (предупреждение)."""
    try:
        return load_price_catalog_sync(DB_PATH)
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Снимок прайса недоступен: %s", exc)
        return PriceCatalog()


UPLOAD_CHUNK = 1024 * 1024


async def _read_upload_limited(
    file: UploadFile,
    *,
    max_mb: int,
    label: str = "файл",
) -> bytes:
    """Прочитать загрузку с ограничением размера, не съедая память целиком.

    FastAPI/Starlette держит тело в памяти/на диске, но приложение обязано
    само проверить лимит и отказаться до записи на диск.
    """
    limit = max(1, int(max_mb)) * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                413,
                f"{label.capitalize()} больше лимита {max_mb} МБ",
            )
        chunks.append(chunk)
    return b"".join(chunks)

TYPE_LABELS = {
    "lower_base": "Нижняя база",
    "upper_base": "Верхний модуль",
    "penal": "Пенал",
    "wardrobe": "Шкаф",
    "table": "Стол",
    "counter": "Стойка",
    "open_unit": "Открытая тумба",
    "shelf_unit": "Стеллаж",
    "column": "Колонна",
    "tumbler": "Тумба",
    "corner": "Угловой",
}

def validate_web_startup() -> None:
    """Fail-closed: в prod веб без реестра менеджеров не запускается."""
    validate_web_auth_startup()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_web_startup()
    backup_database()
    migrate_json()
    await ensure_library_db()
    yield


app = FastAPI(
    title="ПРО МЕБЕЛЬ — расчёт",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)
app.include_router(annotation_web.router)
app.include_router(workbench_web.router)


@app.exception_handler(PolicyUnavailableError)
async def policy_unavailable_handler(
    request: Request, exc: PolicyUnavailableError
) -> JSONResponse:
    """Не подменять политику при недоступной БД — явная ошибка 503."""
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.middleware("http")
async def manager_auth(request: Request, call_next):
    """Аутентификация менеджера; владелец берётся из identity, не из заголовка."""
    path = request.url.path
    manager = resolve_manager(request)
    request.state.manager = manager
    protected = path.startswith(("/api/", "/recognition-diagnostics/runs/"))
    if (
        protected
        and path not in {"/api/session"}
        and settings.is_production
        and not settings.manager_tokens
    ):
        return JSONResponse(
            {"detail": "Веб-интерфейс не настроен: нет WEB_MANAGER_TOKEN"},
            status_code=503,
        )
    if (
        protected
        and path not in {"/api/session"}
        and manager is None
    ):
        return JSONResponse(
            {"detail": "Нужна аутентификация менеджера"}, status_code=401
        )
    return await call_next(request)


@app.post("/api/session")
async def create_session(request: Request, payload: dict = Body(default={})):  # noqa: B008
    """Войти по токену менеджера и получить подписанную HttpOnly-cookie."""
    token = str(payload.get("token") or "").strip()
    if not token:
        authorization = request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
    if not token:
        token = request.headers.get("X-Manager-Token", "").strip()

    identities = settings.manager_tokens
    if not identities:
        if settings.is_production:
            return JSONResponse(
                {"detail": "Веб-интерфейс не настроен: нет менеджеров"},
                status_code=503,
            )
        return session_response(ManagerIdentity("local"))

    identity = identity_for_token(token)
    if identity is None:
        return JSONResponse({"detail": "Неверный токен менеджера"}, status_code=401)
    return session_response(identity)


@app.delete("/api/session")
async def delete_session():
    """Выйти: удалить cookie сессии."""
    return clear_session_response()


@app.get("/api/session")
async def current_session(request: Request) -> dict:
    manager = require_manager(request)
    return {"manager": manager.id, "role": manager.role}


@app.get("/healthz")
async def healthz() -> JSONResponse:
    """Проверка живости: процесс и БД."""
    database_ok = True
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("select 1"))
    except Exception:  # noqa: BLE001 — health не должен падать
        database_ok = False
    payload = {"status": "ok" if database_ok else "degraded", "database": database_ok}
    return JSONResponse(payload, status_code=200 if database_ok else 503)


@app.get("/api/catalog/problems")
async def catalog_problems() -> JSONResponse:
    """Экран проблемных позиций каталога (JSON для веб-панели)."""
    from app.services.catalog_health import problem_items

    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = [
            dict(row)
            for row in connection.execute(
                "select id, internal_id, name, category, brand, manufacturer, "
                "unit_price, price_unit, thickness_mm, sheet_width_mm, "
                "sheet_height_mm, pack_size, sku, manufacturer_sku, "
                "confirmation_status from price_items where is_active=1 "
                "order by category, name"
            )
        ]
    finally:
        connection.close()
    problems = problem_items(rows)
    by_issue: dict[str, int] = {}
    for item in problems:
        for issue in item["issues"]:
            by_issue[issue] = by_issue.get(issue, 0) + 1
    return JSONResponse(
        {
            "active": len(rows),
            "problems": len(problems),
            "by_issue": by_issue,
            "items": problems[:200],
        }
    )


@app.get("/confirmation/{quote_id}", response_class=HTMLResponse)
async def confirmation_page(quote_id: str, request: Request) -> HTMLResponse:
    """P2: подтверждение распознанной конструкции менеджером."""
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден")
    _require_quote_owner(request, data)
    modules = data.get("modules") or []
    payload = json.dumps(modules, ensure_ascii=False).replace("</", "<\\/")
    rows = []
    for index, module in enumerate(modules):
        facades = module.get("facades") or {}
        drawers = module.get("drawers") or {}
        rows.append(
            f"<tr id='row{index}'><td>{index + 1}</td><td>{module.get('type')}</td>"
            f"<td><input id='w{index}' type='number' value='{module.get('width', 0)}'></td>"
            f"<td><input id='d{index}' type='number' value='{module.get('depth', 0)}'></td>"
            f"<td><input id='h{index}' type='number' value='{module.get('height', 0)}'></td>"
            f"<td><input id='doors{index}' type='number' value='{facades.get('count', 0)}'></td>"
            f"<td><input id='drawers{index}' type='number' value='{drawers.get('count', 0)}'></td>"
            f"<td><button onclick='removeModule({index})'>×</button></td></tr>"
        )
    html = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>Подтверждение конструкции</title>
<style>body{{font-family:Arial;margin:24px}}table{{border-collapse:collapse}}
td,th{{border:1px solid #999;padding:6px}}input{{width:80px}}</style></head><body>
<h1>Подтверждение конструкции</h1>
<p>Проверьте габариты, двери и ящики. После сохранения пересчитываются
деталировка, себестоимость и три КП.</p>
<div id="materials"><em>Загрузка материалов…</em></div>
<div>Шаблон: <select id="tpl_select"></select>
№ модуля <input id="tpl_index" type="number" value="1" style="width:50px">
<button onclick="applyTemplate()">Применить шаблон</button>
<button onclick="saveToLibrary()">Сохранить модуль в библиотеку</button></div>
<table><thead><tr><th>#</th><th>Тип</th><th>Ширина, мм</th><th>Глубина, мм</th>
<th>Высота, мм</th><th>Двери</th><th>Ящики</th><th></th></tr></thead><tbody>
{''.join(rows)}
</tbody></table>
<p><button onclick="addModule()">Добавить модуль</button>
<button onclick="recalc()">Пересчитать</button></p>
<pre id="result"></pre>
<div id="details"></div>
<script id="mods" type="application/json">{payload}</script>
<script>
const QUOTE = {json.dumps(quote_id)};
const modules = JSON.parse(document.getElementById('mods').textContent);
let materialsChanged = false;
const SELECT_TITLES = {{ldsp: 'ЛДСП', facades: 'Фасады', edge: 'Кромка',
  hinges: 'Петли', drawers: 'Ящики', handles: 'Ручки'}};
async function loadOptions() {{
  const box = document.getElementById('materials');
  try {{
    const response = await fetch('/api/catalog/options');
    const data = await response.json();
    box.innerHTML = '';
    Object.entries(SELECT_TITLES).forEach(([key, title]) => {{
      const label = document.createElement('label');
      label.textContent = title + ': ';
      const select = document.createElement('select');
      select.id = 'sel_' + key;
      const empty = document.createElement('option');
      empty.value = ''; empty.textContent = 'по умолчанию';
      select.appendChild(empty);
      (data[key] || []).forEach((item) => {{
        const option = document.createElement('option');
        option.value = item.id;
        option.textContent = item.name + ' — ' + item.unit_price + ' ₽';
        select.appendChild(option);
      }});
      select.onchange = () => {{ materialsChanged = true; }};
      label.appendChild(select);
      box.appendChild(label);
      box.appendChild(document.createElement('br'));
    }});
  }} catch (error) {{
    box.textContent = 'Каталог недоступен: ' + error;
  }}
}}
loadOptions();
let libraryModules = [];
async function loadLibrary() {{
  const response = await fetch('/api/module-library');
  const data = await response.json();
  libraryModules = data.modules || [];
  const select = document.getElementById('tpl_select');
  libraryModules.forEach((item) => {{
    const option = document.createElement('option');
    option.value = item.id;
    option.textContent = (item.confirmed ? '✓ ' : '· ') + item.title;
    select.appendChild(option);
  }});
}}
loadLibrary();
function applyTemplate() {{
  const id = document.getElementById('tpl_select').value;
  const index = Number(document.getElementById('tpl_index').value) - 1;
  const template = libraryModules.find((item) => item.id === id);
  if (!template || !modules[index]) return;
  const module = modules[index];
  module.type = template.functional_type;
  module.width = template.dimensions.width_mm;
  module.depth = template.dimensions.depth_mm;
  module.height = template.dimensions.height_mm;
  module.facades = {{count: template.facades.count, type: template.facades.type}};
  module.drawers = {{count: template.drawers.count}};
  module.shelves = template.shelves;
  module.partitions = template.partitions;
  module.template_key = template.id;
  module.construction = template.construction;
  module.assumptions = template.assumptions;
  document.getElementById('w' + index).value = module.width;
  document.getElementById('d' + index).value = module.depth;
  document.getElementById('h' + index).value = module.height;
  document.getElementById('doors' + index).value = module.facades.count;
  document.getElementById('drawers' + index).value = module.drawers.count;
}}
function removeModule(index) {{
  modules[index]._deleted = true;
  document.getElementById('row' + index).hidden = true;
}}
function addModule() {{
  const index = modules.length;
  modules.push({{type: 'lower_base', width: 600, depth: 560, height: 720,
    quantity: 1, facades: {{count: 1}}, drawers: {{count: 0}},
    source: 'manager'}});
  const row = document.createElement('tr');
  row.innerHTML = '<td>' + (index + 1) + '</td><td><input id="type' + index +
    '" value="lower_base"></td>' +
    '<td><input id="w' + index + '" type="number" value="600"></td>' +
    '<td><input id="d' + index + '" type="number" value="560"></td>' +
    '<td><input id="h' + index + '" type="number" value="720"></td>' +
    '<td><input id="doors' + index + '" type="number" value="1"></td>' +
    '<td><input id="drawers' + index + '" type="number" value="0"></td>' +
    '<td><button onclick="removeModule(' + index + ')">×</button></td>';
  row.id = 'row' + index;
  document.querySelector('tbody').appendChild(row);
}}
async function saveToLibrary() {{
  const index = Number(document.getElementById('tpl_index').value) - 1;
  const module = modules[index];
  if (!module) return;
  const approvedBy = prompt('Кто из технологов подтвердил конструкцию?');
  if (!approvedBy) return;
  const response = await fetch('/api/module-library/save', {{
    method: 'POST', headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{
      approved_by: approvedBy,
      module: {{
        id: 'mgr:' + Date.now(),
        title: module.template_key || module.type,
        functional_type: module.type,
        dimensions: {{width_mm: module.width, depth_mm: module.depth,
          height_mm: module.height}},
        facades: module.facades || {{count: 0}},
        drawers: module.drawers || {{count: 0}},
        construction: module.construction || {{}},
        assumptions: module.assumptions || [],
      }},
    }}),
  }});
  const data = await response.json();
  alert(response.ok ? 'Сохранено, модулей: ' + data.count
    : 'Ошибка: ' + (data.detail || response.status));
}}
async function recalc() {{
  const active = modules.filter(m => !m._deleted);
  active.forEach((m) => {{
    const i = modules.indexOf(m);
    m.width = Number(document.getElementById('w'+i).value);
    m.depth = Number(document.getElementById('d'+i).value);
    m.height = Number(document.getElementById('h'+i).value);
    m.facades = Object.assign({{}}, m.facades || {{}}, {{count: Number(document.getElementById('doors'+i).value)}});
    m.drawers = Object.assign({{}}, m.drawers || {{}}, {{count: Number(document.getElementById('drawers'+i).value)}});
  }});
  const payload = {{modules: active}};
  if (materialsChanged) {{
    payload.materials = {{}};
    payload.hardware = {{}};
    ['ldsp', 'facades', 'edge'].forEach((key) => {{
      const value = document.getElementById('sel_' + key).value;
      if (value) payload.materials[key] = {{id: Number(value)}};
    }});
    ['hinges', 'drawers', 'handles'].forEach((key) => {{
      const value = document.getElementById('sel_' + key).value;
      if (value) payload.hardware[key] = {{id: Number(value)}};
    }});
  }}
  const response = await fetch('/api/recalc/' + QUOTE, {{
    method: 'POST', headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify(payload)
  }});
  const data = await response.json();
  document.getElementById('result').textContent = response.ok
    ? 'Себестоимость: ' + data.totals.cost_price + ' ₽, наличка: ' + data.totals.final_cash + ' ₽'
    : 'Ошибка: ' + (data.detail || response.status);
  const details = document.getElementById('details');
  details.innerHTML = '';
  (data.module_details || []).forEach((item) => {{
    const block = document.createElement('div');
    block.innerHTML = '<h4>Модуль ' + item.index + ' (' + item.type + '), кромка ' +
      item.edge_m + ' м</h4>';
    const list = document.createElement('ul');
    item.parts.forEach((part) => {{
      const row = document.createElement('li');
      row.textContent = part.name + ': ' + part.width_mm + '×' + part.height_mm +
        '×' + part.thickness_mm + ', ' + part.quantity + ' шт';
      list.appendChild(row);
    }});
    block.appendChild(list);
    details.appendChild(block);
  }});
}}
</script></body></html>"""
    return HTMLResponse(html)


MODULE_LIBRARY_PATH = Path("docs") / "module_library_2026-12-13.json"
REAL_KITCHEN_B_DIR = Path("docs") / "bazis" / "real_kitchen_02"
REAL_KITCHEN_B_IMAGES = REAL_KITCHEN_B_DIR / "b_acceptance"
REAL_KITCHEN_B_MODEL = REAL_KITCHEN_B_DIR / "b3d" / "REAL_KITCHEN_02_B_ACTUAL.b3d"


@app.get("/api/module-library")
async def module_library() -> JSONResponse:
    """Библиотека конструктивных модулей: 15 шаблонов + 10 эталонов."""
    path = MODULE_LIBRARY_PATH
    if not path.exists():
        return JSONResponse({"version": None, "count": 0, "modules": []})
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


def _real_kitchen_b_data() -> tuple[dict, dict]:
    comparison_path = REAL_KITCHEN_B_DIR / "B_ACTUAL_COMPARISON_2026-12-15.json"
    manifest_path = REAL_KITCHEN_B_DIR / "B_ACTUAL_MODULES_2026-12-15.json"
    if not comparison_path.exists() or not manifest_path.exists():
        return {}, {}
    return (
        json.loads(comparison_path.read_text(encoding="utf-8")),
        json.loads(manifest_path.read_text(encoding="utf-8")),
    )


@app.get("/api/real-kitchen-02/b-modules")
async def real_kitchen_b_modules() -> JSONResponse:
    comparison, manifest = _real_kitchen_b_data()
    return JSONResponse({
        "comparison": comparison,
        "manifest": manifest,
        "model_available": REAL_KITCHEN_B_MODEL.is_file(),
    })


@app.get("/api/real-kitchen-02/b-image/{filename}")
async def real_kitchen_b_image(filename: str) -> FileResponse:
    if "/" in filename or "\\" in filename or not filename.endswith(".svg"):
        raise HTTPException(404, "Изображение не найдено")
    path = REAL_KITCHEN_B_IMAGES / filename
    if not path.is_file():
        raise HTTPException(404, "Изображение не найдено")
    return FileResponse(path, media_type="image/svg+xml")


@app.get("/api/real-kitchen-02/b3d")
async def real_kitchen_b3d() -> FileResponse:
    if not REAL_KITCHEN_B_MODEL.is_file():
        raise HTTPException(404, "Модель B3D ещё не собрана")
    return FileResponse(
        REAL_KITCHEN_B_MODEL,
        media_type="application/octet-stream",
        filename="REAL_KITCHEN_02_B_ACTUAL.b3d",
    )


@app.get("/api/working-library")
async def working_library_list() -> JSONResponse:
    """Опубликованная рабочая библиотека конструкций с версиями и журналом."""
    return JSONResponse(await load_library_db())


WORKING_LIBRARY_DIR = Path("docs") / "bazis" / "working_library"
ACCEPTANCE_MEDIA = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".pdf": "application/pdf",
    ".b3d": "application/octet-stream",
    ".blend": "application/octet-stream",
    ".json": "application/json",
}


def _acceptance_entry(
    order_id: str | None,
    snapshot_id: str | None,
    tier: str | None,
) -> dict[str, Any]:
    try:
        return resolve_snapshot(
            load_registry(),
            order_id=order_id,
            snapshot_id=snapshot_id,
            tier=tier,
        )
    except KeyError as exc:
        raise HTTPException(
            404, "Заказ или версия расчётного снимка не найдены"
        ) from exc


def _acceptance_file(
    entry: dict[str, Any], name: str
) -> FileResponse:
    files = acceptance_files(entry)
    path = files.get(name)
    if path is None or not path.is_file():
        raise HTTPException(404, "Файл приёмки не найден")
    return FileResponse(
        path,
        media_type=ACCEPTANCE_MEDIA.get(
            path.suffix.lower(), "application/octet-stream"
        ),
        filename=path.name,
    )


def _acceptance_payload_from_entry(
    order_id: str | None,
    snapshot_id: str | None,
    tier: str | None,
) -> dict[str, Any]:
    entry = _acceptance_entry(order_id, snapshot_id, tier)
    try:
        return acceptance_payload(
            order_id=str(entry["order_id"]),
            snapshot_id=str(entry["snapshot_id"]),
        )
    except FileNotFoundError as exc:
        raise HTTPException(404, "Артефакты приёмки ещё не собраны") from exc


@app.get("/api/orders/{order_id}/snapshots")
async def order_snapshots(order_id: str) -> JSONResponse:
    registry = load_registry()
    order = (registry.get("orders") or {}).get(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    return JSONResponse(order)


@app.get("/api/orders/{order_id}/snapshots/{snapshot_id}/acceptance")
async def order_snapshot_acceptance(
    order_id: str, snapshot_id: str
) -> JSONResponse:
    return JSONResponse(
        _acceptance_payload_from_entry(order_id, snapshot_id, None)
    )


@app.get(
    "/api/orders/{order_id}/snapshots/{snapshot_id}/acceptance/asset/{name}"
)
async def order_snapshot_acceptance_asset(
    order_id: str, snapshot_id: str, name: str
) -> FileResponse:
    entry = _acceptance_entry(order_id, snapshot_id, None)
    return _acceptance_file(entry, name)


@app.get("/api/orders/{order_id}/snapshots/{snapshot_id}/acceptance/visual")
async def order_snapshot_acceptance_visual(
    order_id: str, snapshot_id: str
) -> FileResponse:
    entry = _acceptance_entry(order_id, snapshot_id, None)
    return _acceptance_file(entry, "order_svg")


@app.get("/api/working-library/acceptance")
async def working_library_acceptance(
    order_id: str | None = None,
    snapshot_id: str | None = None,
    tier: str | None = "base",
) -> JSONResponse:
    """Совместимый вход: без явного снимка берётся первый заказ/ступень."""
    return JSONResponse(
        _acceptance_payload_from_entry(order_id, snapshot_id, tier)
    )


@app.get("/api/working-library/acceptance/visual/{tier}")
async def working_library_acceptance_visual(tier: str) -> FileResponse:
    entry = _acceptance_entry(None, None, tier)
    return _acceptance_file(entry, "order_svg")


@app.get("/api/working-library/acceptance/asset/{name}")
async def working_library_acceptance_asset(name: str) -> FileResponse:
    entry = _acceptance_entry(None, None, "base")
    return _acceptance_file(entry, name)


_ACCEPTANCE_CSS = """
body{font-family:Arial,Segoe UI,sans-serif;margin:24px;color:#18212f;
background:#f4f6fa}
h1{margin:0 0 6px;font-size:26px} h2{margin:0 0 10px;font-size:19px}
.muted{color:#5d6b80;font-size:13px}
.banner{background:#fff3cd;border:1px solid #f0c36d;padding:12px 16px;
border-radius:10px;margin:16px 0}
.card{background:#fff;border:1px solid #d9e0ea;border-radius:14px;
padding:18px 20px;margin:16px 0}
.kpis{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0}
.kpi{background:#f7f9fc;border:1px solid #e6ebf2;border-radius:9px;
padding:9px 12px;min-width:150px}
.kpi b{display:block;font-size:16px;margin-top:3px}
table{border-collapse:collapse;width:100%;font-size:12px;margin-top:8px}
th,td{text-align:left;padding:5px 7px;border-bottom:1px solid #eef2f6;
vertical-align:top}
th{background:#f7f9fc;position:sticky;top:0}
.scroll{max-height:360px;overflow:auto;border:1px solid #e2e8f0;
border-radius:8px}
.tiers a{display:inline-block;margin:3px 6px 3px 0;padding:6px 12px;
background:#fff;border:1px solid #cbd5e1;border-radius:999px;
text-decoration:none;color:#18212f}
.tiers a.active{background:#2f6fed;color:#fff;border-color:#2f6fed}
.badge{padding:2px 7px;border-radius:999px;font-size:11px;
background:#eef2f6}
.badge.blocking{background:#fdecec;color:#a61b1b}
.badge.warn{background:#fff6e5;color:#8a5a00}
.badge.ok{background:#e8f7ee;color:#146c37}
.issue{padding:8px 10px;border-left:4px solid #d64545;background:#fdf3f3;
margin:6px 0;border-radius:6px}
figure{margin:10px 0} img{max-width:100%;border:1px solid #d9e0ea;
border-radius:10px;background:#fff}
details{margin-top:8px} summary{cursor:pointer;color:#2f6fed}
"""


def _acceptance_page_html(data: dict[str, Any]) -> str:
    e = html.escape

    def money(value: Any) -> str:
        if value is None:
            return "—"
        return f"{float(value):,.2f}".replace(",", " ")

    order_id = str(data.get("order_id") or data.get("project") or "")
    snapshot_id = str(data.get("snapshot_id") or "")
    assets = set(data.get("geometry", {}).get("available_assets") or [])
    base_asset = (
        f"/api/orders/{quote(order_id, safe='')}/snapshots/"
        f"{quote(snapshot_id, safe='')}/acceptance/asset/"
    )
    geo = data.get("geometry") or {}
    detailing = data.get("detailing") or {}
    cutting = data.get("cutting") or {}
    procurement = data.get("procurement") or {}
    cost = data.get("cost") or {}
    profit = data.get("profit") or {}
    issues = data.get("blocking_issues") or []
    tiers = "".join(
        f'<a class="{"active" if item.get("snapshot_id") == snapshot_id else ""}" '
        f'href="/orders/{quote(order_id, safe="")}/snapshots/'
        f'{quote(str(item.get("snapshot_id") or ""), safe="")}/acceptance">'
        f'{e(str(item.get("tier_name") or item.get("tier") or ""))}</a>'
        for item in data.get("order_snapshots") or []
    )
    module_rows = "".join(
        f"<tr><td>{e(str(item.get('name')))}</td>"
        f"<td>{e(str(item.get('panels')))}</td>"
        f"<td>{e(str((item.get('bounds') or {}).get('min')))}</td>"
        f"<td>{e(str((item.get('bounds') or {}).get('max')))}</td></tr>"
        for item in geo.get("modules") or []
    )
    position_rows = "".join(
        f"<tr><td>{e(str(key))}</td>"
        f"<td>{e(str(value.get('x_mm')))}</td>"
        f"<td>{e(str(value.get('y_mm')))}</td>"
        f"<td>{e(str(value.get('width_mm')))}×"
        f"{e(str(value.get('height_mm')))}×"
        f"{e(str(value.get('depth_mm')))}</td></tr>"
        for key, value in (geo.get("positions") or {}).items()
    )
    product_rows = "".join(
        f"<tr><td>{e(str(item.get('module')))}</td>"
        f"<td>{e(str(item.get('name')))}</td>"
        f"<td>{e(str(item.get('panels')))}</td></tr>"
        for item in detailing.get("products") or []
    )
    panel_rows = "".join(
        f"<tr><td>{e(str(item.get('name')))}</td>"
        f"<td>{e(str(item.get('material')))}</td>"
        f"<td>{e(str(item.get('length_mm')))}×"
        f"{e(str(item.get('width_mm')))}×"
        f"{e(str(item.get('thickness_mm')))}</td>"
        f"<td>{e(str(item.get('quantity')))}</td></tr>"
        for item in detailing.get("panels") or []
    )
    nesting_rows = "".join(
        f"<tr><td>{e(str(item.get('key')))}</td>"
        f"<td>{e(str(item.get('source')))}</td>"
        f"<td>{e(str(item.get('sheets')))}</td>"
        f"<td>{e(str(item.get('waste_percent')))}</td>"
        f"<td>{e(str(item.get('sheet_format_mm')))}</td></tr>"
        for item in cutting.get("nesting") or []
    )
    line_rows = "".join(
        f"<tr><td>{e(str(item.get('article')))}</td>"
        f"<td>{e(str(item.get('source')))}</td>"
        f"<td>{e(str(item.get('price_name')))}</td>"
        f"<td>{e(str(item.get('quantity')))} {e(str(item.get('unit')))}</td>"
        f"<td>{money(item.get('amount_rub'))}</td>"
        f"<td><span class=\"badge "
        f"{'warn' if item.get('cost_class') == 'alternative' else ''}\">"
        f"{e(str(item.get('cost_class')))}</span></td></tr>"
        for item in procurement.get("lines") or []
    )
    missing_rows = "".join(
        f"<tr><td>{e(str(item.get('source')))}</td>"
        f"<td>{e(str(item.get('reason')))}</td>"
        f"<td>{e(str(item.get('category')))}</td></tr>"
        for item in procurement.get("missing") or []
    )
    issue_rows = "".join(
        f'<div class="issue"><b>{e(str(item.get("code")))}</b> '
        f'[{e(str(item.get("severity")))}] — '
        f'{e(str(item.get("message")))}</div>'
        for item in issues
    )
    component_rows = "".join(
        f"<tr><td>{e(str(key))}</td><td>{money(value)}</td></tr>"
        for key, value in (cost.get("components") or {}).items()
    )
    visual_svg = ""
    if "order_svg" in assets:
        visual_svg = (
            f'<figure><figcaption>Визуализация заказа '
            f'{e(str(data.get("tier_name")))} (SVG)</figcaption>'
            f'<img src="{e(base_asset + "order_svg")}" alt="Заказ"></figure>'
        )
    file_links = []
    for asset_name, label in (
        ("b3d", "B3D"),
        ("blend", "Blender"),
        ("snapshot", "JSON снимка"),
    ):
        if asset_name in assets:
            file_links.append(
                f'<a href="{e(base_asset + asset_name)}">{label}</a>'
            )
    file_links_html = " · ".join(file_links) or "Файлов для скачивания нет."
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>Итоговая приёмка {e(order_id)}</title><style>{_ACCEPTANCE_CSS}</style>
</head><body>
<h1>Итоговая приёмка заказа {e(order_id)}</h1>
<div class="muted">Версия {e(str(data.get("order_version")))} · снимок
{e(snapshot_id[:12])} · комплектация {e(str(data.get("tier_name")))} ·
production_verified=false · статус {e(str(data.get("status")))}</div>
<div class="tiers">{tiers}</div>
<div class="banner"><b>Заказ не подтверждён.</b> Открытых блокирующих
замечаний: {len(issues)}. Ни одна подпись технолога не подставлена
автоматически.</div>

<div class="card" id="geometry"><h2>Геометрия</h2>
<div class="kpis">
<div class="kpi">Панелей<b>{e(str(geo.get("total_panels")))}</b></div>
<div class="kpi">Модулей<b>{len(geo.get("modules") or [])}</b></div>
<div class="kpi">B3D SHA-256<b class="muted">{e(str((geo.get("b3d") or {}).get("sha256")))}</b></div>
</div>
<p>{file_links_html}</p>
<table><thead><tr><th>Модуль</th><th>Панелей</th><th>Min</th><th>Max</th></tr></thead>
<tbody>{module_rows}</tbody></table>
<details><summary>Фактические координаты модулей</summary>
<table><thead><tr><th>Модуль</th><th>X</th><th>Y</th><th>Ш×В×Г</th></tr></thead>
<tbody>{position_rows}</tbody></table></details></div>

<div class="card" id="detailing"><h2>Деталировка</h2>
<p>Изделий: {e(str(detailing.get("product_count")))} · панелей:
{e(str(detailing.get("panel_count")))}.</p>
<table><thead><tr><th>Модуль</th><th>Изделие</th><th>Панелей</th></tr></thead>
<tbody>{product_rows}</tbody></table>
<details><summary>Полная деталировка (панели)</summary>
<div class="scroll"><table><thead><tr><th>Деталь</th><th>Материал</th>
<th>Д×Ш×Т, мм</th><th>Кол-во</th></tr></thead><tbody>{panel_rows}</tbody>
</table></div></details></div>

<div class="card" id="cutting"><h2>Раскрой</h2>
<div class="kpis"><div class="kpi">Листов<b>{e(str(cutting.get("total_sheets")))}</b></div>
<div class="kpi">Групп раскроя<b>{e(str(cutting.get("groups")))}</b></div></div>
<table><thead><tr><th>Ключ</th><th>Материал</th><th>Листов</th>
<th>Отход, %</th><th>Формат листа, мм</th></tr></thead>
<tbody>{nesting_rows}</tbody></table></div>

<div class="card" id="procurement"><h2>Закупка</h2>
<div class="kpis">
<div class="kpi">Известная закупка<b>{money(procurement.get("purchase_known"))} ₽</b></div>
<div class="kpi">Подтверждённая<b>{money(procurement.get("purchase_confirmed"))} ₽</b></div>
<div class="kpi">Альтернативная<b>{money(procurement.get("purchase_alternative"))} ₽</b></div>
<div class="kpi">Допущения<b>{money(procurement.get("purchase_assumed"))} ₽</b></div>
<div class="kpi">Неподтв. количества<b>{money(procurement.get("purchase_unverified_quantity"))} ₽</b></div>
</div>
<p class="muted">Строк закупки: {e(str(procurement.get("lines_total")))}.
Альтернативные строки не входят в подтверждённую сумму.</p>
<p class="muted">Тип снимка: {e(str(data.get("snapshot_kind")))}.</p>
<details open><summary>Строки закупки</summary>
<div class="scroll"><table><thead><tr><th>Артикул</th><th>Источник</th>
<th>Позиция прайса</th><th>Кол-во</th><th>Сумма, ₽</th><th>Класс</th></tr></thead>
<tbody>{line_rows}</tbody></table></div></details>
<h3>Недостающие позиции</h3>
<table><thead><tr><th>Источник</th><th>Причина</th><th>Категория</th></tr></thead>
<tbody>{missing_rows}</tbody></table></div>

<div class="card" id="cost"><h2>Себестоимость</h2>
<table><thead><tr><th>Компонент</th><th>Сумма, ₽</th></tr></thead>
<tbody>{component_rows}</tbody></table>
<div class="kpis">
<div class="kpi">Изготовление<b>{money(cost.get("manufacturing"))} ₽</b></div>
<div class="kpi">Монтаж<b>{money(cost.get("installation"))} ₽</b></div>
<div class="kpi">Проектирование<b>{money(cost.get("design"))} ₽</b></div>
<div class="kpi">Прочие<b>{money(cost.get("overhead"))} ₽</b></div>
<div class="kpi">Доставка<b>{money(cost.get("delivery_client"))} ₽</b></div>
<div class="kpi">Итого база<b>{money(cost.get("subtotal"))} ₽</b></div>
</div></div>

<div class="card" id="profit"><h2>Прибыль</h2>
<div class="kpis">
<div class="kpi">Прибыль<b>{money(profit.get("profit"))} ₽</b></div>
<div class="kpi">Зарплаты<b>{money(profit.get("salaries"))} ₽</b></div>
<div class="kpi">Мебель наличными<b>{money(profit.get("furniture_cash"))} ₽</b></div>
<div class="kpi">Итог наличными<b>{money(profit.get("final_cash"))} ₽</b></div>
<div class="kpi">Итог безнал<b>{money(profit.get("final_noncash"))} ₽</b></div>
</div></div>

<div class="card" id="visualization"><h2>Визуализация</h2>
{f'<figure><figcaption>Фактическая сборка (Blender preview)</figcaption><img src="{e(base_asset + "preview")}" alt="Заказ"></figure>' if "preview" in assets else ""}
{visual_svg}
<p class="muted">Файлы: {file_links_html}</p></div>

<div class="card" id="blocking"><h2>Блокирующие замечания</h2>
{issue_rows or "<p>Блокирующих замечаний нет.</p>"}</div>
<p class="muted">Данные — {e(str(data.get("snapshot_file")))},
манифест фактической сборки и рабочая библиотека. Рабочая БД и
финансовая политика не изменялись.</p>
</body></html>"""


@app.get(
    "/orders/{order_id}/snapshots/{snapshot_id}/acceptance",
    response_class=HTMLResponse,
)
async def order_snapshot_acceptance_page(
    order_id: str, snapshot_id: str
) -> HTMLResponse:
    payload = _acceptance_payload_from_entry(order_id, snapshot_id, None)
    return HTMLResponse(_acceptance_page_html(payload))


@app.get("/working-library/acceptance", response_class=HTMLResponse)
async def working_library_acceptance_page(
    order_id: str | None = None,
    snapshot_id: str | None = None,
    tier: str | None = "base",
) -> HTMLResponse:
    payload = _acceptance_payload_from_entry(order_id, snapshot_id, tier)
    return HTMLResponse(_acceptance_page_html(payload))


@app.post("/api/working-library/approve")
async def working_library_approve(
    request: Request,
    payload: dict = Body(...),  # noqa: B008
) -> JSONResponse:
    """Подтверждение версии только авторизованной ролью manager/technologist."""
    manager = require_manager(request)
    requested_role = str(payload.get("role") or manager.role)
    if requested_role not in {"manager", "technologist"}:
        raise HTTPException(400, "role должен быть manager или technologist")
    if manager.role != requested_role:
        raise HTTPException(
            403,
            "Подтверждение доступно только пользователю с соответствующей ролью",
        )
    construction_id = str(payload.get("construction_id") or "")
    if not construction_id:
        raise HTTPException(400, "Нужен construction_id")
    try:
        version = int(payload.get("version"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "Нужна целая версия конструкции") from exc
    evidence = str(payload.get("evidence") or "").strip()
    b3d_sha = str(payload.get("b3d_sha256") or "").strip()
    spec_sha = str(payload.get("spec_sha256") or "").strip()
    version_hash = str(payload.get("version_hash") or "").strip()
    if not evidence or not b3d_sha or not spec_sha or not version_hash:
        raise HTTPException(
            400,
            "Нужны evidence, b3d_sha256, spec_sha256 и version_hash",
        )
    identity = {
        "id": manager.id,
        "role": manager.role,
        "authorized": True,
        "at": datetime.now(UTC).isoformat(),
    }
    try:
        record = await approve_library_version(
            construction_id,
            version=version, role=requested_role, identity=identity,
            evidence=evidence, b3d_sha256=b3d_sha, spec_sha256=spec_sha,
            expected_version_hash=version_hash,
        )
    except KeyError as exc:
        raise HTTPException(404, "Конструкция не найдена") from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return JSONResponse({
        "construction_id": record.get("id"),
        "version": record.get("version"),
        "status": record.get("status"),
        "approval_status": record.get("approval_status"),
        "approvals": record.get("approvals"),
    })


@app.get("/real-kitchen-02/b", response_class=HTMLResponse)
async def real_kitchen_b_page() -> HTMLResponse:
    """Технологическая приёмка фактических модулей B с изображениями B3D."""
    comparison, manifest = _real_kitchen_b_data()
    modules = comparison.get("modules") or []
    manifest_by_id = {
        str(row.get("id")): row for row in manifest.get("modules") or []
    }
    cards: list[str] = []
    for row in modules:
        module_id = str(row.get("id"))
        source = manifest_by_id.get(module_id) or {}
        images: list[str] = []
        for view, label in (
            ("front_external", "B3D: фасад"),
            ("front_internal", "B3D: внутренние панели"),
            ("side_internal", "B3D: боковой разрез"),
        ):
            rel = (row.get("images") or {}).get(view)
            if not rel:
                continue
            file_name = Path(rel).name
            path = REAL_KITCHEN_B_IMAGES / file_name
            if not path.is_file():
                continue
            images.append(
                f'<figure>{path.read_text(encoding="utf-8")}'
                f'<figcaption>{html.escape(label)}</figcaption></figure>'
            )
        discrepancies = "".join(
            f'<li class="{html.escape(str(item.get("severity") or "warning"))}">'
            f'<b>{html.escape(str(item.get("code")))}</b>: '
            f'{html.escape(str(item.get("message")))}'
            f'<small>ожидалось: {html.escape(str(item.get("expected")))}; '
            f'факт: {html.escape(str(item.get("actual")))}</small></li>'
            for item in row.get("discrepancies") or []
        ) or "<li>явных расхождений состава не найдено</li>"
        panels = "".join(
            "<tr>"
            f'<td>{html.escape(str(panel.get("name") or ""))}</td>'
            f'<td>{html.escape(str(panel.get("material") or ""))}</td>'
            f'<td>{html.escape(str(panel.get("w") or ""))}×'
            f'{html.escape(str(panel.get("h") or ""))}×'
            f'{html.escape(str(panel.get("t") or ""))}</td>'
            "</tr>"
            for panel in source.get("panels") or []
        )
        expected = row.get("expected") or {}
        actual = row.get("actual") or {}
        cards.append(f"""
<section class="card">
  <div class="card-head">
    <div><h2>{html.escape(module_id)} · {html.escape(str(row.get('purpose')))}</h2>
    <p class="muted">{html.escape(str(row.get('source_name') or ''))}</p></div>
    <span class="badge {html.escape(str(row.get('status')))}">
      {html.escape(str(row.get('status')))}</span>
  </div>
  <p class="muted">Цель: {html.escape(str(row.get('target_mm')))} · корпус B:
  {html.escape(str(row.get('actual_mm')))} · габарит B3D:
  {html.escape(str(source.get('model_bounds_mm')))}</p>
  <div class="images">{''.join(images)}</div>
  <div class="two">
    <div><h3>Расхождения с PRO100</h3><ul class="issues">{discrepancies}</ul></div>
    <div><h3>Фактические панели B3D</h3>
      <div class="scroll"><table><thead><tr><th>Деталь</th><th>Материал</th>
      <th>Ш×В×Т, мм</th></tr></thead><tbody>{panels}</tbody></table></div>
    </div>
  </div>
  <p class="muted">Состав: ожидается {html.escape(str(expected))};
  фактически {html.escape(str(actual))}</p>
</section>""")
    summary = comparison.get("summary") or {}
    model_link = (
        '<a href="/api/real-kitchen-02/b3d">Скачать собранный B3D</a>'
        if REAL_KITCHEN_B_MODEL.is_file() else "B3D-файл ещё не скопирован в docs"
    )
    content = "".join(cards) or "<p>Нет данных B_ACTUAL_COMPARISON.</p>"
    page = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>REAL-KITCHEN-02 · приёмка B</title>
<style>
body {{ margin:0; background:#f3f5f8; color:#172033;
  font:15px/1.45 -apple-system,Segoe UI,Arial,sans-serif; }}
header {{ background:#172033; color:#fff; padding:22px 32px; }}
header h1 {{ margin:0 0 8px; font-size:24px; }}
.wrap {{ max-width:1500px; margin:0 auto; padding:22px 28px 50px; }}
.banner {{ background:#fff3cd; border:1px solid #f0c36d; padding:12px 16px;
  border-radius:10px; margin-bottom:18px; }}
.card {{ background:#fff; border:1px solid #d9e0ea; border-radius:14px;
  margin:0 0 22px; padding:20px; box-shadow:0 2px 10px #1720330a; }}
.card-head {{ display:flex; justify-content:space-between; gap:16px; align-items:start; }}
.card h2 {{ margin:0 0 4px; font-size:19px; }}
.muted {{ color:#64748b; font-size:13px; }}
.images {{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr));
  gap:12px; margin:16px 0; }}
figure {{ margin:0; background:#10151f; border-radius:10px; overflow:hidden; }}
figure svg {{ display:block; width:100%; height:auto; }}
figcaption {{ color:#cbd5e1; font-size:12px; padding:7px 9px; }}
.two {{ display:grid; grid-template-columns:1fr 1.2fr; gap:18px; }}
@media (max-width:950px) {{ .images,.two {{ grid-template-columns:1fr; }} }}
h3 {{ font-size:14px; margin:4px 0 9px; color:#334155; }}
.issues {{ margin:0; padding-left:19px; }}
.issues li {{ margin:0 0 9px; }}
.issues li.blocking {{ color:#b42318; }}
.issues li.warning {{ color:#9a6700; }}
.issues small {{ display:block; color:#64748b; }}
.badge {{ padding:5px 10px; border-radius:999px; font-size:12px; white-space:nowrap; }}
.badge.blocked {{ background:#fee4e2; color:#b42318; }}
.badge.needs_material_review {{ background:#fff4d6; color:#9a6700; }}
.badge.dimensionally_matched {{ background:#dcfce7; color:#166534; }}
.scroll {{ max-height:330px; overflow:auto; border:1px solid #e2e8f0;
  border-radius:8px; }}
table {{ border-collapse:collapse; width:100%; font-size:12px; }}
th,td {{ text-align:left; padding:6px 8px; border-bottom:1px solid #eef2f6; }}
th {{ position:sticky; top:0; background:#f8fafc; }}
a {{ color:#1d4ed8; }}
</style></head><body>
<header><h1>REAL-KITCHEN-02 · технологическая приёмка B</h1>
<div>Фактические адаптированные модули БАЗИС · {html.escape(str(summary))}</div></header>
<main class="wrap">
<div class="banner">Ни один модуль не подтверждён технологом:
<code>production_verified=false</code>. Это интерфейс приёмки и поиска
расхождений, а не разрешение на производство или цену клиенту.
{model_link}</div>
{content}
</main></body></html>"""
    return HTMLResponse(page)


@app.post("/api/module-library/save")
async def save_module_to_library(payload: dict = Body(...)) -> JSONResponse:  # noqa: B008
    """Сохранить подтверждённую технологом конструкцию в библиотеку."""
    approved_by = str(payload.get("approved_by") or "").strip()
    module = payload.get("module")
    if not approved_by:
        raise HTTPException(400, "Нужно имя технолога, подтвердившего конструкцию")
    if not isinstance(module, dict) or not module.get("functional_type"):
        raise HTTPException(400, "Некорректная конструкция")
    path = MODULE_LIBRARY_PATH
    library = (
        json.loads(path.read_text(encoding="utf-8"))
        if path.exists()
        else {"version": "2026-12-13", "modules": []}
    )
    modules = list(library.get("modules") or [])
    identifier = str(module.get("id") or f"mgr:{len(modules) + 1}")
    if any(item.get("id") == identifier for item in modules):
        raise HTTPException(409, "Модуль с таким id уже есть")
    saved = {
        "id": identifier,
        "title": str(module.get("title") or identifier),
        "functional_type": module["functional_type"],
        "dimensions": module.get("dimensions") or {},
        "construction": module.get("construction") or {},
        "facades": module.get("facades") or {"count": 0},
        "drawers": module.get("drawers") or {"count": 0},
        "source": f"manager_confirmed:{approved_by}",
        "confirmed": True,
        "confidence": "manager",
        "assumptions": list(module.get("assumptions") or []),
        "version": "2026-12-13",
    }
    modules.append(saved)
    library["modules"] = modules
    library["count"] = len(modules)
    library["confirmed"] = sum(1 for item in modules if item.get("confirmed"))
    path.write_text(
        json.dumps(library, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return JSONResponse({"saved": saved, "count": library["count"]}, status_code=201)


@app.get("/api/catalog/options")
async def catalog_options() -> JSONResponse:
    """Активные материалы/фурнитура для выбора менеджером."""
    mapping = {
        "ldsp": ("ЛДСП",),
        "facades": ("Фасады", "МДФ плиты"),
        "edge": ("Кромка",),
        "hinges": ("Петли",),
        "drawers": ("Ящики",),
        "handles": ("Ручки",),
    }
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    result: dict[str, list[dict]] = {}
    try:
        for key, categories in mapping.items():
            placeholders = ",".join("?" for _ in categories)
            rows = connection.execute(
                "select id, name, unit_price, price_unit, category from price_items "
                f"where is_active=1 and category in ({placeholders}) "
                "and unit_price is not null order by name limit 300",
                categories,
            ).fetchall()
            result[key] = [dict(row) for row in rows]
    finally:
        connection.close()
    return JSONResponse(result)


@app.get("/api/catalog/matches")
async def catalog_matches() -> JSONResponse:
    """Сохранённые подтверждённые соответствия."""
    from app.services.price_match_store import list_matches

    return JSONResponse({"matches": list_matches(DB_PATH)})


@app.post("/api/catalog/matches")
async def catalog_match_save(payload: dict) -> JSONResponse:
    """Подтвердить соответствие вручную (защищено middleware менеджера)."""
    from app.services.price_match_store import save_match

    try:
        saved = save_match(
            source_name=str(payload.get("source_name") or ""),
            price_item_id=int(payload.get("price_item_id") or 0),
            source_category=payload.get("source_category"),
            source_unit=payload.get("source_unit"),
            grade=str(payload.get("grade") or "confirmed"),
            confirmed_by=str(payload.get("confirmed_by") or "manager"),
            note=payload.get("note"),
            db_path=DB_PATH,
        )
    except (ValueError, TypeError) as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return JSONResponse({"match": saved}, status_code=201)


def _price_item(connection: sqlite3.Connection, category: str) -> dict | None:
    """Самый дешёвый активный материал категории — значение по умолчанию."""
    row = connection.execute(
        "select * from price_items where is_active=1 and category=? "
        "and unit_price is not null order by unit_price asc limit 1",
        (category,),
    ).fetchone()
    return dict(row) if row else None


def _price_item_like(
    connection: sqlite3.Connection, category: str, like: str
) -> dict | None:
    """Дешёвая позиция выбранного бренда/типа в категории."""
    row = connection.execute(
        "select * from price_items where is_active=1 and category=? "
        "and name like ? and unit_price is not null "
        "order by unit_price asc limit 1",
        (category, f"%{like}%"),
    ).fetchone()
    return dict(row) if row else None


def default_materials() -> tuple[dict, dict]:
    """Материалы и фурнитура по умолчанию из прайса.

    MVP: выбор материалов в вебе пока не делается, берём базовые позиции
    из БД, чтобы смета была в рублях, а не нулевая.
    """
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        ldsp = None
        if "sheet_width_mm" in {
            row[1] for row in connection.execute("pragma table_info(price_items)")
        }:
            row = connection.execute(
                "select * from price_items where is_active=1 and category='ЛДСП' "
                "and unit_price is not null and sheet_width_mm is not null "
                "and sheet_height_mm is not null order by unit_price asc limit 1"
            ).fetchone()
            ldsp = dict(row) if row else None
        ldsp = ldsp or _price_item(connection, "ЛДСП")
        edge = _price_item(connection, "Кромка")
        facade = _price_item(connection, "Фасады") or _price_item(connection, "МДФ плиты")
        hinges = _price_item(connection, "Петли")
        drawers = _price_item(connection, "Ящики")
        ldsp = _price_item_like(connection, "ЛДСП", "LAMARTY") or ldsp
        edge = _price_item_like(connection, "Кромка", "EGGER 0,8") or edge
        facade = _price_item_like(connection, "Фасады", "МАТОВЫЙ") or facade
        hinges = _price_item_like(connection, "Петли", "Боярд") or hinges
        drawers = _price_item_like(connection, "Ящики", "Avantech") or drawers
        handles = _price_item(connection, "Ручки")
    finally:
        connection.close()

    materials: dict[str, Any] = {}
    if ldsp:
        materials["ldsp"] = {
            "id": ldsp["id"],
            "name": ldsp["name"],
            "price": ldsp["unit_price"],
            "price_unit": ldsp["price_unit"],
            "thickness_mm": ldsp["thickness_mm"],
            "brand": ldsp["brand"],
            "sheet_width_mm": ldsp["sheet_width_mm"],
            "sheet_height_mm": ldsp["sheet_height_mm"],
        }
    if edge:
        materials["edge"] = {
            "id": edge["id"],
            "name": edge["name"],
            "price": edge["unit_price"],
            "price_unit": edge["price_unit"],
        }
    if facade:
        materials["facades"] = {
            "id": facade["id"],
            "name": facade["name"],
            "price": facade["unit_price"],
            "price_unit": facade["price_unit"],
        }

    hardware: dict[str, Any] = {}
    if hinges:
        hardware["hinges"] = {
            "id": hinges["id"],
            "name": hinges["name"],
            "price": hinges["unit_price"],
        }
    if drawers:
        hardware["drawers"] = {
            "id": drawers["id"],
            "name": drawers["name"],
            "price": drawers["unit_price"],
        }
    if handles:
        hardware["handles"] = {
            "id": handles["id"],
            "name": handles["name"],
            "price": handles["unit_price"],
        }
    return materials, hardware


def _module_row(module: Any) -> dict:
    """Строка таблицы: тип по-русски, габариты, двери, ящики."""
    kind = str(getattr(module, "type", "") or "")
    facades = getattr(module, "facades", None) or {}
    drawers = getattr(module, "drawers", None) or {}
    return {
        "type": TYPE_LABELS.get(kind, kind or "модуль"),
        "type_key": kind,
        "width": int(getattr(module, "width", 0) or 0),
        "depth": int(getattr(module, "depth", 0) or 0),
        "height": int(getattr(module, "height", 0) or 0),
        "quantity": int(getattr(module, "quantity", 1) or 1),
        "doors": int(facades.get("count") or 0) if isinstance(facades, dict) else 0,
        "drawers": int(drawers.get("count") or 0) if isinstance(drawers, dict) else 0,
        "shelves": int(getattr(module, "shelves", 0) or 0),
        "niches": getattr(module, "niches", None),
        "needs_confirmation": bool(
            getattr(module, "needs_confirmation", False)
        ),
        "uncertain_fields": list(
            getattr(module, "uncertain_fields", None) or []
        ),
    }


@app.get("/sales", response_class=HTMLResponse)
async def sales_manual_page() -> str:
    return SALES_MANUAL_HTML


RECOGNITION_DIAGNOSTICS_HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Диагностика распознавания — ПРО МЕБЕЛЬ</title>
<style>
:root {
  color-scheme:light;
  --bg:#f7f3ec; --surface:rgba(255,253,249,.86); --surface-2:rgba(255,255,255,.62);
  --line:rgba(126,97,55,.18); --gold:#b28545; --gold-2:#8a632c;
  --ink:#211b14; --muted:#776e62; --danger:#b3261e;
  --shadow:0 24px 64px rgba(91,68,35,.12);
}
*{box-sizing:border-box}
body{
  margin:0;font-family:"Segoe UI",system-ui,sans-serif;color:var(--ink);min-height:100vh;
  background:
    radial-gradient(1100px 600px at 78% -10%,rgba(216,181,115,.34),transparent 62%),
    radial-gradient(900px 520px at 0% 100%,rgba(196,146,120,.18),transparent 58%),
    linear-gradient(135deg,#fbf8f2,#f2ebe0 55%,#faf5ec);
  background-size:180% 180%;animation:bgDrift 24s ease-in-out infinite;
}
a{color:var(--gold-2)}
.topbar{
  position:sticky;top:0;z-index:50;display:flex;flex-wrap:wrap;gap:16px;
  align-items:center;justify-content:space-between;padding:16px 30px;
  background:rgba(255,252,246,.82);backdrop-filter:blur(18px);
  border-bottom:1px solid var(--line);
}
.brand{display:flex;align-items:center;gap:13px;text-decoration:none;color:var(--ink)}
.brand-mark{
  width:42px;height:42px;display:grid;place-items:center;border-radius:12px;
  background:linear-gradient(135deg,#e9cc98,#b28545);color:#2a1c0b;
  font-family:Georgia,"Times New Roman",serif;font-weight:700;
}
.brand-name{display:block;font-family:Georgia,"Times New Roman",serif;font-size:19px;letter-spacing:.18em;line-height:1.1}
.brand-sub{display:block;margin-top:4px;color:var(--muted);font-size:10px;letter-spacing:.18em;text-transform:uppercase}
nav{display:flex;flex-wrap:wrap;gap:7px}
nav a{color:var(--muted);text-decoration:none;font-size:13px;padding:9px 14px;border-radius:999px;border:1px solid transparent;transition:transform .2s ease,background .2s ease,color .2s ease}
nav a:hover{color:var(--gold-2);background:rgba(178,133,69,.10);transform:translateY(-1px)}
nav a.active{color:#fdf6e8;font-weight:600;background:linear-gradient(135deg,#2f2418,#4a3823);border-color:rgba(255,255,255,.25)}
.shell{max-width:1120px;margin:0 auto;padding:38px 22px 80px}
h1{font-family:Georgia,"Times New Roman",serif;font-weight:500;font-size:clamp(28px,4vw,44px);margin:0 0 10px}
h2{font-family:Georgia,"Times New Roman",serif;font-weight:500;font-size:19px;margin:0 0 10px}
.lead{color:var(--muted);font-size:14px;line-height:1.65;margin:0 0 24px;max-width:760px}
.panel{
  background:var(--surface);border:1px solid var(--line);border-radius:18px;
  padding:20px;margin-bottom:16px;box-shadow:var(--shadow);backdrop-filter:blur(12px);
  animation:riseIn .55s cubic-bezier(.2,.8,.2,1) both;
}
.panel:nth-of-type(2){animation-delay:.07s}
.panel:nth-of-type(3){animation-delay:.12s}
.muted{color:var(--muted);font-size:12px}.err{color:var(--danger);white-space:pre-wrap}
button{
  padding:8px 14px;border:1px solid var(--line);border-radius:999px;
  background:rgba(255,255,255,.72);color:var(--ink);cursor:pointer;font:inherit;
  transition:transform .2s ease,border-color .2s ease,box-shadow .2s ease;
}
button:hover{border-color:var(--gold);transform:translateY(-2px);box-shadow:0 10px 22px rgba(91,68,35,.10)}
button:active{transform:translateY(0) scale(.98)}
button.primary{background:linear-gradient(135deg,#e9cc98,#b28545);border-color:transparent;color:#24170a;font-weight:600;box-shadow:0 10px 24px rgba(150,108,52,.18)}
input,select,textarea{
  background:rgba(255,255,255,.90) !important;color:var(--ink) !important;
  border:1px solid rgba(126,97,55,.26) !important;border-radius:8px;padding:7px 9px;font:inherit;
}
table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid rgba(126,97,55,.12);padding:8px 7px;text-align:left;font-size:13px}
th{color:var(--gold);font-size:11px;text-transform:uppercase;letter-spacing:.1em}
pre{
  background:rgba(255,255,255,.72);border:1px solid rgba(126,97,55,.14);
  border-radius:10px;padding:10px;overflow:auto;max-height:360px;font-size:12px;color:#352c22;
}
.run{cursor:pointer;transition:background .2s ease}.run:hover{background:rgba(178,133,69,.09)}
.gallery{display:flex;flex-wrap:wrap;gap:10px}.gallery figure{margin:0;max-width:300px}
.gallery img{max-width:100%;border:1px solid var(--line);border-radius:8px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
details{margin:6px 0}summary{cursor:pointer;font-weight:600}
@keyframes bgDrift{0%,100%{background-position:0% 50%}50%{background-position:100% 50%}}
@keyframes riseIn{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:translateY(0)}}
@media (max-width:760px){
  .topbar{padding:14px 16px}.brand-sub{display:none}
  .shell{padding:26px 16px 60px}.grid{grid-template-columns:1fr}
}
@media (prefers-reduced-motion:reduce){*{transition:none !important;animation:none !important}}
</style>
</head>
<body>
<header class="topbar">
  <a class="brand" href="/">
    <span class="brand-mark">ПМ</span>
    <span><span class="brand-name">ПРО МЕБЕЛЬ</span><span class="brand-sub">корпусная мебель · расчёт и КП</span></span>
  </a>
  <nav>
    <a href="/">Главная</a>
    <a href="/sales">Ручной калькулятор</a>
    <a href="/recognition-workbench">Распознавание корпусов</a>
    <a class="active" href="/recognition-diagnostics">Диагностика распознавания</a>
  </nav>
</header>
<main class="shell">
<h1>Диагностика распознавания</h1>
<p class="lead">Технический журнал для технолога и разработчика: здесь видны исходный лист, промпт, сырые ответы модели, этапы постобработки и итоговая разметка каждого запуска. Для расчёта откройте ручной калькулятор, для правки корпусов — рабочий стол распознавания.</p>
<div class="panel">
  <p>Каждый запуск распознавания из Web сохраняет исходную страницу, изображения,
  промпт, сырые ответы API, stages постобработки, причины исключений и итоговую разметку.</p>
  <input id="file" type="file" accept=".jpg,.jpeg,.png,.webp,.bmp">
  <button class="primary" id="analyzeBtn" onclick="analyzeAndTrace()">Распознать и сохранить трассу</button>
  <div id="uploadStatus" class="muted"></div>
  <div id="uploadError" class="err"></div>
</div>
<div class="panel">
  <h2>Запуски</h2>
  <div id="runs">Загрузка…</div>
</div>
<div id="detail"></div>
</main>
<script>
const filesUrl=(id,name)=>`/recognition-diagnostics/runs/${encodeURIComponent(id)}/files/${name}`;
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function jsonBox(obj){const p=el('pre');p.textContent=JSON.stringify(obj,null,2);return p}
async function loadRuns(){
  const root=document.getElementById('runs');
  try{
    const response=await fetch('/api/recognition-diagnostics/runs');
    const data=await response.json();
    root.innerHTML='';
    if(!data.runs||!data.runs.length){root.textContent='Запусков пока нет.';return}
    const table=el('table');
    table.innerHTML='<thead><tr><th>Запуск</th><th>Статус</th><th>Модель</th><th>Этапов</th><th>Модулей</th><th>Время, с</th></tr></thead>';
    const tbody=el('tbody');
    for(const run of data.runs){
      const tr=el('tr');tr.className='run';tr.id='run-'+run.run_id;
      tr.onclick=()=>showRun(run.run_id);
      const cells=[
        run.run_id+' '+(run.source||''),
        run.status||'',
        run.model||run.provider||'',
        String(run.stages??''),
        String(run.final_modules??''),
        String(run.elapsed_s??''),
      ];
      for(const value of cells){const td=el('td',value);tr.appendChild(td)}
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);root.appendChild(table);
  }catch(err){root.textContent='Не удалось загрузить запуски: '+err}
}
async function showRun(runId){
  const root=document.getElementById('detail');root.innerHTML='Загрузка трассы…';
  try{
    const response=await fetch(`/api/recognition-diagnostics/runs/${encodeURIComponent(runId)}`);
    const data=await response.json();
    if(!response.ok) throw new Error(data.detail||JSON.stringify(data));
    root.innerHTML='';
    const panel=el('div','','panel');
    panel.appendChild(el('h2','Трасса '+runId));
    const summary=el('div');
    summary.innerHTML=`<b>Статус:</b> ${data.status||''} · <b>Время:</b> ${data.elapsed_s??'—'} с ·
      <b>Стоимость:</b> ${data.cost??'провайдер не вернул'} ·
      <b>Модель:</b> ${data.model||'—'} (${data.provider||'—'})<br>
      <span class="muted">prompt: ${data.prompt_version||'—'} · sha256: ${data.prompt_sha256||'—'}</span>`;
    panel.appendChild(summary);
    if(data.error)panel.appendChild(el('p','Ошибка: '+data.error,'err'));
    root.appendChild(panel);

    const replay=el('div','','panel');
    replay.appendChild(el('h2','Повторная обработка сохранённых наблюдений'));
    replay.appendChild(el('p','Укажите общий габарит — размеры будут пересчитаны без нового вызова модели. Размеры корпусов можно править перед передачей в параметрический калькулятор.','muted'));
    const replayGrid=el('div');
    replayGrid.innerHTML='<label>Ширина, мм<br><input id="rp_width" type="number" min="1" style="width:90px"></label> '+
      '<label>Высота, мм<br><input id="rp_height" type="number" min="1" style="width:90px"></label> '+
      '<label>Глубина, мм<br><input id="rp_depth" type="number" min="1" style="width:90px"></label> '+
      '<br><span class="muted">Привязки рядов (если известны):</span><br>'+
      '<label>Ш нижнего <input id="rp_lower_width" type="number" min="1" style="width:70px"></label> '+
      '<label>Ш верхнего <input id="rp_upper_width" type="number" min="1" style="width:70px"></label> '+
      '<label>Ш пеналов <input id="rp_penal_width" type="number" min="1" style="width:70px"></label> '+
      '<label>В нижнего <input id="rp_lower_height" type="number" min="1" style="width:70px"></label> '+
      '<label>В верхнего <input id="rp_upper_height" type="number" min="1" style="width:70px"></label> '+
      '<label>В пеналов <input id="rp_penal_height" type="number" min="1" style="width:70px"></label><br>'+
      '<button type="button" id="rp_go" onclick="reprocessRun(\''+runId+'\')">Обработать наблюдения</button>'+
      '<span id="rp_status" class="muted"></span>';
    replay.appendChild(replayGrid);
    const rpError=el('div','','err');rpError.id='rp_error';replay.appendChild(rpError);
    const rpResult=el('div');rpResult.id='rp_result';replay.appendChild(rpResult);
    root.appendChild(replay);

    const images=el('div','','panel');
    images.appendChild(el('h2','Исходные и обработанные изображения'));
    const gallery=el('div','','gallery');
    for(const image of data.images||[]){
      const fig=el('figure');
      const img=el('img');img.src=filesUrl(runId,image.name);img.alt=image.role||image.name;
      fig.appendChild(img);
      fig.appendChild(el('figcaption',`${image.role||''} ${image.width_px||'?'}×${image.height_px||'?'}`, 'muted'));
      gallery.appendChild(fig);
    }
    images.appendChild(gallery);
    if(data.source_document){
      const link=el('a','Исходный документ: '+data.source_document.name);
      link.href=filesUrl(runId,data.source_document.file);link.target='_blank';
      images.appendChild(link);
    }
    const promptWrap=el('div');
    promptWrap.appendChild(el('p','Полный промпт'));
    if(data.prompts&&data.prompts.length){
      for(const prompt of data.prompts){
        const block=el('details');
        block.appendChild(el('summary',`pass ${prompt.pass} · ${prompt.version||''} · ${prompt.sha256||''}`));
        if(prompt.file){
          const link=el('a','файл промпта');
          link.href=filesUrl(runId,prompt.file);link.target='_blank';
          block.appendChild(link);
        }
        block.appendChild(jsonBox(prompt.text||''));
        promptWrap.appendChild(block);
      }
    } else if(data.prompt){
      promptWrap.appendChild(jsonBox({prompt:data.prompt,version:data.prompt_version,sha256:data.prompt_sha256}));
      const promptLink=el('a','файл prompt.txt');
      promptLink.href=filesUrl(runId,'files/prompt.txt');promptLink.target='_blank';
      promptWrap.appendChild(promptLink);
    }
    images.appendChild(promptWrap);
    root.appendChild(images);

    const objects=el('div','','panel');
    objects.appendChild(el('h2','Итоговые объекты и координаты'));
    objects.appendChild(jsonBox(data.final_modules||[]));
    if(data.overlay&&data.overlay.file){
      const overlay=el('img');overlay.src=filesUrl(runId,data.overlay.file);
      overlay.style.maxWidth='100%';overlay.alt='Итоговая разметка';
      objects.appendChild(overlay);
    }
    root.appendChild(objects);

    const events=el('div','','panel');
    events.appendChild(el('h2','Исключённые, объединённые и изменённые объекты'));
    events.appendChild(jsonBox(data.events||[]));
    root.appendChild(events);

    const api=el('div','','panel');
    api.appendChild(el('h2','Ответы API, модель и стоимость'));
    api.appendChild(jsonBox(data.api||[]));
    root.appendChild(api);

    const stages=el('div','','panel');
    stages.appendChild(el('h2','Этапы парсинга и постобработки'));
    for(const stage of data.stages||[]){
      const details=el('details');
      const summary=el('summary',`${stage.index}. ${stage.name} · pass ${stage.pass} · ${stage.elapsed_s} с`);
      details.appendChild(summary);
      details.appendChild(jsonBox(stage));
      stages.appendChild(details);
    }
    root.appendChild(stages);
  }catch(err){root.innerHTML='';root.appendChild(el('p','Не удалось загрузить трассу: '+err,'err'))}
}
async function analyzeAndTrace(){
  const error=document.getElementById('uploadError');error.textContent='';
  const status=document.getElementById('uploadStatus');status.textContent='Распознавание…';
  const input=document.getElementById('file');
  if(!input.files.length){error.textContent='Выберите изображение';status.textContent='';return}
  const button=document.getElementById('analyzeBtn');button.disabled=true;
  try{
    const form=new FormData();form.append('file',input.files[0]);
    const response=await fetch('/api/analyze',{method:'POST',body:form});
    const data=await response.json();
    if(!response.ok)throw new Error(data.detail||JSON.stringify(data));
    status.textContent='Готово. Трасса: '+(data.diagnostics_run_id||'не создана');
    await loadRuns();
    if(data.diagnostics_run_id) await showRun(data.diagnostics_run_id);
  }catch(err){error.textContent=err.message||String(err);status.textContent=''}
  finally{button.disabled=false}
}
let replayModules=[];
let replaySalesRows=[];
function renderReplayTable(modules,salesRows){
  const box=document.getElementById('rp_result');box.innerHTML='';
  replayModules=(modules||[]).map(m=>({...m}));
  replaySalesRows=Array.isArray(salesRows)?JSON.parse(JSON.stringify(salesRows)):[];
  if(!replayModules.length){box.textContent='Корпуса не собраны: проверьте наблюдения и размеры.';return}
  const table=el('table');
  table.innerHTML='<thead><tr><th>Тип</th><th>Ш</th><th>В</th><th>Г</th><th>Двери</th><th>Ящики</th><th>Полки</th></tr></thead>';
  const tbody=el('tbody');
  replayModules.forEach((m,index)=>{
    const tr=el('tr');
    const fac=m.facades||{}, dr=m.drawers||{};
    const values=[
      ['type',m.type||'lower_base'],
      ['width',m.width||0],
      ['height',m.height||0],
      ['depth',m.depth||0],
      ['doors',fac.count||0],
      ['drawers',dr.count||0],
      ['shelves',m.sales_explicit_shelves===true?(m.shelves??''):''],
    ];
    for(const [field,value] of values){
      const td=el('td');const input=el('input');
      input.type=field==='type'?'text':'number';
      input.value=value;input.style.width=field==='type'?'110px':'70px';
      input.oninput=()=>{
        if(field==='type')m.type=input.value;
        else if(field==='doors')m.facades={...(m.facades||{}),count:Number(input.value)||0};
        else if(field==='drawers')m.drawers={...((m.drawers||{})),count:Number(input.value)||0};
        else m[field]=Number(input.value)||0;
      };
      td.appendChild(input);tr.appendChild(td);
    }
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);box.appendChild(table);
  const send=el('button','Передать в параметрический калькулятор');send.className='primary';
  send.onclick=()=>{
    const rows=replayModules.map((m,index)=>{
      let row=null;
      if(replaySalesRows.length===replayModules.length){
        row={...JSON.parse(JSON.stringify(replaySalesRows[index]||{})),
          width:Number(m.width)||0,height:Number(m.height)||0,depth:Number(m.depth)||0};
        const doors=Number((m.facades||{}).count)||0;
        const drawers=Number((m.drawers||{}).count)||0;
        row.doors=doors;row.drawers=drawers;
        if(Array.isArray(row.fronts)){
          const fd=row.fronts.filter(f=>f.kind==='hinged'||f.kind==='lift').length;
          const fr=row.fronts.filter(f=>f.kind==='drawer').length;
          if(fd!==doors||fr!==drawers)delete row.fronts;
        }
        if(row.shelves===undefined||row.shelves===null)delete row.shelves;
        if(m.sales_explicit_shelves===true&&m.shelves!==undefined)row.shelves=Number(m.shelves)||0;
        return row;
      }
      const kind=m.type||'lower_base';
      const glass=!!m.has_glass;
      const type=kind==='upper_base'&&glass?'upper_glass':(
        kind==='penal'||kind==='wardrobe'?'penal':(
          kind==='open_unit'||kind==='shelf_unit'?'open':(
            kind==='upper_base'?'upper_base':(kind==='drawer_base'?'drawer_base':'lower_base'))));
      const doors=Number((m.facades||{}).count)||0;
      const drawers=Number((m.drawers||{}).count)||0;
      row={type,width:Number(m.width)||0,height:Number(m.height)||0,depth:Number(m.depth)||0,
        doors,drawers,opening:'hinged'};
      if(m.sales_explicit_shelves===true&&m.shelves!==undefined)row.shelves=Number(m.shelves)||0;
      return row;
    });
    sessionStorage.setItem('salesDraftModules',JSON.stringify({modules:rows}));
    window.location='/sales';
  };
  box.appendChild(send);
}
async function reprocessRun(runId){
  const error=document.getElementById('rp_error');error.textContent='';
  const status=document.getElementById('rp_status');status.textContent='Обработка…';
  const num=id=>{const v=document.getElementById(id).value;return v===''?undefined:Number(v)};
  const payload={
    width_mm:num('rp_width'),
    height_mm:num('rp_height'),
    depth_mm:num('rp_depth'),
    lower_width_mm:num('rp_lower_width'),
    upper_width_mm:num('rp_upper_width'),
    penal_width_mm:num('rp_penal_width'),
    lower_height_mm:num('rp_lower_height'),
    upper_height_mm:num('rp_upper_height'),
    penal_height_mm:num('rp_penal_height'),
  };
  try{
    const response=await fetch('/api/recognition-diagnostics/runs/'+encodeURIComponent(runId)+'/reprocess',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data=await response.json();
    if(!response.ok)throw new Error(data.detail||JSON.stringify(data));
    status.textContent='Получено объектов: '+(data.objects||[]).length+', корпусов: '+(data.modules||[]).length;
    renderReplayTable(data.modules||[],data.sales_rows||[]);
  }catch(err){error.textContent=err.message||String(err);status.textContent=''}
}
loadRuns();
</script>
</body>
</html>"""


@app.get("/recognition-diagnostics", response_class=HTMLResponse)
async def recognition_diagnostics_page() -> str:
    return RECOGNITION_DIAGNOSTICS_HTML


def _can_view_trace(manager: ManagerIdentity, trace: dict[str, Any]) -> bool:
    """Трасса доступна владельцу; технолог видит все, prod без владельца — нет."""
    if manager.role == "technologist":
        return True
    owner = str(trace.get("owner") or "").strip()
    if owner:
        return owner == manager.id
    return not settings.is_production


def _trace_for_manager(request: Request, run_id: str) -> tuple[Any, dict[str, Any]]:
    manager = require_manager(request)
    trace = load_recognition_run(run_id)
    if trace is None:
        raise HTTPException(404, "Трасса распознавания не найдена")
    if not _can_view_trace(manager, trace):
        raise HTTPException(403, "Нет доступа к диагностической трассе")
    return manager, trace


@app.get("/api/recognition-diagnostics/runs")
async def recognition_diagnostics_runs(request: Request) -> JSONResponse:
    manager = require_manager(request)
    return JSONResponse({
        "runs": [
            run for run in list_recognition_runs()
            if _can_view_trace(manager, run)
        ]
    })


@app.get("/api/recognition-diagnostics/runs/{run_id}")
async def recognition_diagnostics_run(run_id: str, request: Request) -> JSONResponse:
    _, data = _trace_for_manager(request, run_id)
    return JSONResponse(data)


@app.get("/recognition-diagnostics/runs/{run_id}/files/{filename:path}")
async def recognition_diagnostics_file(
    run_id: str, filename: str, request: Request
) -> FileResponse:
    _, _trace = _trace_for_manager(request, run_id)
    directory = recognition_run_directory(run_id)
    if directory is None:
        raise HTTPException(404, "Трасса распознавания не найдена")
    target = (directory / filename).resolve()
    if directory.resolve() not in target.parents and target != directory.resolve():
        raise HTTPException(403, "Некорректный файл трассы")
    if not target.is_file():
        raise HTTPException(404, "Файл трассы не найден")
    return FileResponse(target)


def _dimension_value(payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key not in payload or payload.get(key) is None:
            continue
        value = payload.get(key)
        if isinstance(value, bool):
            raise HTTPException(400, f"{key}: ожидается число")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, f"{key}: ожидается число") from exc
        if not (0 < number < 100000):
            raise HTTPException(400, f"{key}: недопустимый размер")
        return number
    return None


@app.post("/api/recognition-diagnostics/runs/{run_id}/reprocess")
async def recognition_diagnostics_reprocess(
    run_id: str, request: Request
) -> JSONResponse:
    """Пересобрать сохранённые наблюдения с ручными габаритами, без VLM."""
    _, trace = _trace_for_manager(request, run_id)
    directory = recognition_run_directory(run_id)
    if directory is None:
        raise HTTPException(404, "Трасса распознавания не найдена")
    raw = load_saved_observation(directory)
    if raw is None:
        raise HTTPException(
            400, "В трассе нет сохранённых наблюдений для повторной обработки"
        )
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "ожидается JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "ожидается объект")
    overall = payload.get("overall") if isinstance(payload.get("overall"), dict) else {}
    source = {**payload, **overall}
    width = _dimension_value(source, ("width_mm", "width", "total_width_mm"))
    height = _dimension_value(source, ("height_mm", "height", "total_height_mm"))
    depth = _dimension_value(source, ("depth_mm", "depth"))
    row_widths: dict[str, float] = {}
    row_heights: dict[str, float] = {}
    for row in ("lower", "upper", "penal"):
        nested_width = (
            source.get("row_widths")
            if isinstance(source.get("row_widths"), dict)
            else {}
        )
        nested_height = (
            source.get("row_heights")
            if isinstance(source.get("row_heights"), dict)
            else {}
        )
        width_value = _dimension_value(
            {"value": source.get(f"{row}_width_mm")}, ("value",),
        )
        if width_value is None:
            width_value = _dimension_value(nested_width, (row,))
        if width_value is not None:
            row_widths[row] = width_value
        height_value = _dimension_value(
            {"value": source.get(f"{row}_height_mm")}, ("value",),
        )
        if height_value is None:
            height_value = _dimension_value(nested_height, (row,))
        if height_value is not None:
            row_heights[row] = height_value
    result = reprocess_observation(
        raw,
        width_mm=width,
        height_mm=height,
        depth_mm=depth,
        row_widths=row_widths,
        row_heights=row_heights,
        zone_type=str(trace.get("zone_type") or raw.get("zone_type") or "") or None,
        row_overrides=(
            payload.get("row_overrides")
            if isinstance(payload.get("row_overrides"), dict)
            else None
        ),
    )
    result["run_id"] = run_id
    result["diagnostics_url"] = f"/recognition-diagnostics#run-{run_id}"
    result["owner"] = str(trace.get("owner") or "")
    result["source"] = trace.get("source")
    try:
        target = directory / "files" / "reprocessed.json"
        target.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as exc:
        logger.warning("Не удалось сохранить результат повторной обработки: %s", exc)
    return JSONResponse(result)


@app.post("/api/sales/quote")
async def sales_manual_quote(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="ожидается JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ожидается объект")
    try:
        return JSONResponse(estimate_manual_order(payload))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sales/parse-text")
async def sales_manual_parse_text(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="ожидается JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ожидается объект")
    try:
        return JSONResponse(parse_order_text(str(payload.get("text") or "")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sales/kp", response_class=HTMLResponse)
async def sales_manual_kp(request: Request) -> HTMLResponse:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="ожидается JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ожидается объект")
    try:
        result = estimate_manual_order(payload)
        return HTMLResponse(render_client_kp(result, payload))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sales/estimate", response_class=HTMLResponse)
async def sales_manual_internal_estimate(request: Request) -> HTMLResponse:
    """Внутренняя смета для менеджера: себестоимость, прибыль, закупка."""
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="ожидается JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ожидается объект")
    try:
        result = estimate_manual_order(payload)
        return HTMLResponse(render_internal_estimate(result, payload))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sales/params")
async def sales_manual_params(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="ожидается JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ожидается объект")
    try:
        rows, warnings = generate_module_rows(payload)
        return JSONResponse({"modules": rows, "layout_warnings": warnings})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return INDEX_HTML


UPLOAD_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".pdf", ".sto", ".txt"}


def _project_payload(project: ImportedProject) -> dict[str, Any]:
    """Краткая карточка проекта: без тяжёлых строк деталировки."""
    pages = []
    for page in project.pages:
        can_render = project.source_type == "pdf" and page.source_page is not None
        ready = bool(page.image_path) or can_render
        pages.append(
            {
                "index": page.index,
                "source_page": page.source_page,
                "width_mm": page.width_mm,
                "height_mm": page.height_mm,
                "width_px": page.width_px,
                "height_px": page.height_px,
                "room_id": page.room_id,
                "room_name": page.room_name,
                "view_type": page.view_type,
                "view_group": page.view_group,
                "ready": ready,
                "url": (
                    f"/api/projects/{project.project_id}/pages/{page.index}"
                    if ready
                    else None
                ),
            }
        )
    metadata = project.metadata or {}
    details_count = int(metadata.get("details_count") or 0)
    return {
        "ok": True,
        "project_id": project.project_id,
        "source_type": project.source_type,
        "original_filename": project.original_filename,
        "status": project.status,
        "pages": pages,
        "warnings": list(project.warnings or []),
        "is_duplicate": project.is_duplicate,
        "ready_for_recognition": bool(pages) or details_count > 0,
        "metadata": {
            "format": metadata.get("format"),
            "page_count": metadata.get("page_count", len(project.pages)),
            "details_count": details_count,
            "panels_count": int(metadata.get("panels_count") or 0),
            "parsed": bool(metadata.get("parsed", True)),
        },
    }


async def _save_upload(file: UploadFile) -> Path:
    name = Path(file.filename or "upload.jpg").name
    suffix = Path(name).suffix.lower() or ".jpg"
    if suffix not in UPLOAD_SUFFIXES:
        raise HTTPException(
            400,
            "Поддерживаются JPG, PNG, WEBP, BMP, PDF и выгрузка ПРО100 "
            "(details.txt или .sto)",
        )
    if suffix == ".txt" and name.lower() != "details.txt":
        raise HTTPException(
            400,
            "Текстовый файл поддерживается только как details.txt из ПРО100",
        )

    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    upload_dir = INCOMING_DIR / uuid.uuid4().hex
    upload_dir.mkdir()
    target = upload_dir / safe_filename(name)
    if suffix == ".pdf":
        max_mb = settings.import_max_pdf_mb
    elif suffix in {".sto", ".txt"}:
        max_mb = settings.import_max_pro100_mb
    else:
        max_mb = settings.import_max_image_mb
    payload = await _read_upload_limited(file, max_mb=max_mb, label=name)
    try:
        target.write_bytes(payload)
    except OSError as exc:
        raise HTTPException(500, f"Не удалось сохранить файл: {exc}") from exc
    return target


@app.post("/api/projects/import")
async def project_import(file: UploadFile = File(...)) -> JSONResponse:  # noqa: B008
    """Принять изображение, PDF или выгрузку ПРО100 в единое хранилище."""
    source = await _save_upload(file)
    try:
        project = await ProjectImportService(PROJECTS_DIR).import_project(source)
    except ProjectImportError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        shutil.rmtree(source.parent, ignore_errors=True)
    await set_project_status(project.project_id, project.status)
    return JSONResponse(_project_payload(project))


def _project_details_file(project: ImportedProject) -> Path | None:
    for source in project.source_files or []:
        path = Path(source)
        if path.name.lower() == "details.txt" and path.is_file():
            return path
    return None


async def _project_pro100_estimate(project_id: str):
    service = ProjectImportService(PROJECTS_DIR)
    try:
        project = service.store.load(project_id)
    except ProjectImportError as exc:
        raise HTTPException(404, "Проект не найден") from exc
    if project is None:
        raise HTTPException(404, "Проект не найден")
    details_path = _project_details_file(project)
    if details_path is None:
        raise HTTPException(
            400, "В проекте нет деталировки ПРО100 (details.txt)"
        )
    try:
        result = await asyncio.to_thread(
            source_panel_estimate,
            details_path,
            project_id,
            db_path=DB_PATH,
        )
    except Exception as exc:
        logger.exception(
            "Предварительная смета ПРО100 не рассчитана: %s", project_id
        )
        raise HTTPException(
            400, f"Не удалось рассчитать смету по деталировке: {exc}"
        ) from exc
    return project, result


@app.get("/api/projects/{project_id}/pro100-estimate")
async def project_pro100_estimate(project_id: str) -> JSONResponse:
    _project, result = await _project_pro100_estimate(project_id)
    return JSONResponse({"ok": True, **result})


def _preliminary_pro100_kp_html(
    project: ImportedProject, result: dict[str, Any]
) -> str:
    from datetime import datetime

    esc = html.escape
    financial = result.get("financial") or {}
    summary = result.get("summary") or {}
    details_count = int(
        (project.metadata or {}).get("details_count") or 0
    )
    families = summary.get("by_family") or {}
    materials_rows = "".join(
        f"<tr><td>{esc(str(name))}</td>"
        f"<td style='text-align:right'>{float(area or 0):.2f} м²</td></tr>"
        for name, area in families.items()
    ) or "<tr><td>Материалы не определены</td><td></td></tr>"
    procurement_rows = "".join(
        "<tr>"
        f"<td>{esc(str(line.get('price_name') or line.get('source') or ''))}</td>"
        f"<td>{esc(str(line.get('quantity') or ''))} "
        f"{esc(str(line.get('unit') or ''))}</td>"
        "</tr>"
        for line in result.get("lines") or []
    )
    hardware_rows = "".join(
        f"<tr><td>{esc(str(item.get('name') or ''))}</td>"
        f"<td style='text-align:right'>{float(item.get('quantity') or 0):g}</td></tr>"
        for item in result.get("hardware_items") or []
    )
    warnings = result.get("warnings") or []
    warning_html = "".join(
        f"<p class='warning'>{esc(str(item))}</p>" for item in warnings
    )
    missing_count = len(result.get("missing") or [])
    preliminary = not bool(result.get("complete"))
    status_note = (
        "Предварительный расчёт: часть позиций требует подтверждения "
        "технолога и менеджера."
        if preliminary else
        "Расчёт выполнен по модели ПРО100; требуется утверждение менеджером."
    )
    cash = float(
        financial.get("final_cash")
        or result.get("final_cash_diagnostic")
        or 0
    )
    noncash = float(
        financial.get("final_noncash")
        or result.get("final_noncash_diagnostic")
        or 0
    )
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>Предварительное КП — ПРО МЕБЕЛЬ</title>
<style>
body{{font-family:"Segoe UI",Arial,sans-serif;margin:0;background:#f7f3ec;color:#211b14}}
.page{{max-width:900px;margin:0 auto;padding:36px 28px 60px}}
h1{{font-family:Georgia,"Times New Roman",serif;font-weight:500;font-size:34px;margin:0 0 8px}}
.brand{{letter-spacing:.18em;color:#b28545;font-size:12px;text-transform:uppercase;margin-bottom:12px}}
.muted{{color:#776e62;font-size:13px}} .warning{{background:#fff4dc;border-left:4px solid #b28545;padding:10px 14px;border-radius:8px}}
.card{{background:#fffdf9;border:1px solid #e6d9c3;border-radius:14px;padding:18px 20px;margin-top:16px;box-shadow:0 14px 40px rgba(91,68,35,.08)}}
table{{width:100%;border-collapse:collapse;font-size:13px}}td,th{{border-bottom:1px solid #eee4d5;padding:7px 6px;text-align:left;vertical-align:top}}
th{{color:#8a632c;font-size:11px;text-transform:uppercase;letter-spacing:.1em}}
.totals{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:16px}}
.total{{background:#fff8ec;border:1px solid #ead8b8;border-radius:10px;padding:14px}}
.total b{{display:block;font-size:22px;margin-top:5px;color:#6f4f25}}
.notice{{margin-top:20px;padding:12px 15px;border:1px solid #e5c78e;background:#fff8e9;border-radius:10px;font-size:13px}}
@media print{{.page{{padding:0}} .card{{box-shadow:none}}}}
</style></head><body><div class="page">
<div class="brand">ПРО МЕБЕЛЬ · Хабаровск</div>
<h1>Предварительное коммерческое предложение</h1>
<p class="muted">Модель: {esc(project.original_filename or '')} · дата: {datetime.now().strftime('%d.%m.%Y')}</p>
<div class="notice">{esc(status_note)}</div>
<div class="card"><h2>Состав модели</h2>
<p class="muted">Панелей: {int(result.get('panels') or 0)} · строк деталировки: {details_count} · изделий: {int(result.get('products') or 0)}</p>
<table><thead><tr><th>Материалы</th><th style="text-align:right">Площадь</th></tr></thead><tbody>{materials_rows}</tbody></table>
{f'<table><thead><tr><th>Материалы и комплектующие</th><th>Кол-во</th></tr></thead><tbody>{procurement_rows}</tbody></table>' if procurement_rows else ''}
{f'<table><thead><tr><th>Фурнитура из модели</th><th style="text-align:right">Кол-во</th></tr></thead><tbody>{hardware_rows}</tbody></table>' if hardware_rows else '<p class="muted">Фурнитура в модели не задана.</p>'}
{warning_html}
</div>
<div class="totals">
<div class="total">Наличные<b>{cash:,.0f} ₽</b></div>
<div class="total">Безнал<b>{noncash:,.0f} ₽</b></div>
</div>
<div class="notice">Предварительный документ. Не является офертой. Требуется проверка технолога и подтверждение цен. Неподтверждённых позиций: {missing_count}.</div>
</div></body></html>"""


@app.get("/api/projects/{project_id}/pro100-kp", response_class=HTMLResponse)
async def project_pro100_kp(project_id: str) -> HTMLResponse:
    project, result = await _project_pro100_estimate(project_id)
    return HTMLResponse(_preliminary_pro100_kp_html(project, result))


@app.get("/api/projects/{project_id}/status")
async def project_status(project_id: str) -> JSONResponse:
    status = await get_project_status(project_id)
    return JSONResponse(
        {
            "project_id": project_id,
            "status": status,
            "allowed": list(PROJECT_STATUSES),
        }
    )


@app.patch("/api/projects/{project_id}/status")
async def update_project_status(
    project_id: str,
    payload: dict = Body(default={}),  # noqa: B008
) -> JSONResponse:
    status = str(payload.get("status") or "").upper()
    if not is_valid_status(status):
        raise HTTPException(
            400,
            f"Недопустимый статус: {status}. Разрешены: {', '.join(PROJECT_STATUSES)}",
        )
    if not await set_project_status(project_id, status):
        raise HTTPException(500, "Не удалось сохранить статус проекта")
    return JSONResponse({"ok": True, "project_id": project_id, "status": status})


@app.patch("/api/projects/{project_id}/pages/{page_index}")
async def update_project_page(
    project_id: str,
    page_index: int,
    payload: dict = Body(default={}),  # noqa: B008
) -> JSONResponse:
    """Назначить странице помещение и проекцию (модель B)."""
    service = ProjectImportService(PROJECTS_DIR)
    try:
        project = service.store.load(project_id)
    except ProjectImportError as exc:
        # SEC-17: битый id — это 404, а не 500 со stacktrace.
        raise HTTPException(404, "Проект не найден") from exc
    if project is None:
        raise HTTPException(404, "Проект не найден")
    if page_index < 0 or page_index >= len(project.pages):
        raise HTTPException(404, "Страница не найдена")
    page = project.pages[page_index]

    view_type = payload.get("view_type")
    allowed_views = {None, "", "plan", "elevation", "section", "render", "detail"}
    if view_type not in allowed_views:
        raise HTTPException(400, "Неизвестный тип проекции")

    for field_name in ("room_id", "room_name", "view_group"):
        if field_name in payload:
            value = payload.get(field_name)
            text = str(value).strip() if value is not None else ""
            setattr(page, field_name, text[:120] or None)
    if "room_name" in payload and "room_id" not in payload:
        page.room_id = page.room_name
    page.view_type = (str(view_type).strip() or None) if view_type else None
    service.store.save_manifest(project)
    return JSONResponse(
        {
            "ok": True,
            "page": {
                "index": page.index,
                "room_id": page.room_id,
                "room_name": page.room_name,
                "view_type": page.view_type,
                "view_group": page.view_group,
            },
        }
    )


@app.get("/api/projects/{project_id}/pages/{page_index}")
async def project_page(project_id: str, page_index: int) -> FileResponse:
    """Отдать страницу проекта, при необходимости отрендерив её из PDF."""
    service = ProjectImportService(PROJECTS_DIR)
    try:
        page = await asyncio.to_thread(service.ensure_page_image, project_id, page_index)
    except ProjectImportError as exc:
        raise HTTPException(404, str(exc)) from exc
    if not page.image_path:
        raise HTTPException(404, "Страница не отрендерена")
    path = Path(page.image_path).resolve()
    project = service.store.load(project_id)
    storage = Path(project.storage_dir).resolve() if project else None
    if storage is None or not path.is_relative_to(storage):
        raise HTTPException(403, "Некорректный путь страницы")
    if not path.is_file():
        raise HTTPException(404, "Файл страницы отсутствует")
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media)


async def _analyze_image_path(
    image_path: Path,
    *,
    owner: str = "",
    project_id: str | None = None,
    page_index: int = 0,
    pages_total: int = 1,
    source_document: Path | None = None,
    original_name: str | None = None,
) -> dict[str, Any]:
    """Распознать одну страницу и посчитать смету; без HTTP-обёртки."""
    analyzer = GeminiImageAnalyzer()
    trace = RecognitionTrace(
        source_path=image_path,
        source_document=source_document,
        original_name=original_name or image_path.name,
        project_id=project_id,
        page_index=page_index,
        owner=owner,
    )
    analyzer._active_trace = trace
    try:
        modules, zone_type, _materials, confidence, meta = await analyzer.analyze_page(
            image_path, return_meta=True
        )
    except Exception as exc:
        trace.finalize(status="error", error=f"{type(exc).__name__}: {exc}")
        logger.exception("Распознавание не удалось")
        raise HTTPException(502, f"Распознавание не удалось: {exc}") from exc
    finally:
        await analyzer.close()
    meta = dict(meta or {})
    diagnostics = {
        "diagnostics_run_id": trace.run_id,
        "diagnostics_url": f"/recognition-diagnostics#run-{trace.run_id}",
    }
    meta.update(diagnostics)

    if not modules:
        draft = meta.get("unscaled_draft")
        status = "needs_dimensions" if draft else "empty"
        trace.finalize(
            modules=[], meta=meta, status=status,
            confidence=confidence, zone_type=zone_type,
        )
        flags = list(meta.get("quality_flags") or [])
        return {
            "ok": False,
            "recognition_status": status,
            "unscaled_draft": draft,
            "can_issue_kp": False,
            "reason": flags[0] if flags else "модули не найдены",
            "flags": flags,
            "quality_score": meta.get("quality_score"),
            **diagnostics,
        }

    trace.finalize(
        modules=[module_to_dict(module) for module in modules],
        meta=meta,
        status="completed",
        confidence=confidence,
        zone_type=zone_type,
    )
    validation = validate_modules(
        modules,
        page_index=page_index,
        confidence=confidence,
        meta=meta,
    )
    module_dicts = [module_to_dict(module) for module in modules]
    uncertain_questions = [
        f"Модуль {index}: подтвердите "
        + ", ".join(getattr(module, "uncertain_fields", None) or [])
        for index, module in enumerate(modules, start=1)
        if getattr(module, "uncertain_fields", None)
    ]
    needs_review = (
        not validation.can_calculate
        or bool(meta.get("critical"))
        or str(confidence).lower() == "low"
        or any(
            bool(getattr(module, "needs_confirmation", False))
            for module in modules
        )
        or bool(uncertain_questions)
    )
    if needs_review:
        # Неподтверждённое распознавание не теряем: отдаём менеджеру
        # черновик с редактируемым составом в Web-интерфейсе.
        materials, hardware = default_materials()
        result = None
        quote = {}
        if validation.can_calculate:
            try:
                result = calculate_full_cost(
                    module_dicts, materials, hardware, [],
                    zone_type=zone_type,
                    price_book=load_price_book_sync(DB_PATH),
                    settings=load_default_policy_sync(),
                )
                quote = quote_from_result(
                    result, reason="web-review",
                    price_catalog=_price_catalog_snapshot(),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Предварительный расчёт распознавания не выполнен: %s", exc
                )
        quote_id = uuid.uuid4().hex
        await _put_quote(quote_id, {
            "quote": quote,
            "modules": module_dicts,
            "materials": materials,
            "hardware": hardware,
            "validation": validation.as_dict(),
            "zone": zone_type,
            "image": str(image_path),
            "project_id": project_id,
            "page_index": page_index,
            "owner": owner,
            "needs_manager_review": True,
            "review_reasons": list(validation.blocking)
            + list(meta.get("quality_flags") or [])
            + uncertain_questions,
        })
        flags = (
            list(meta.get("quality_flags") or [])
            + list(validation.blocking)
            + list(validation.questions)
            + uncertain_questions
        )
        if not flags:
            flags = ["распознавание требует подтверждения менеджера"]
        return {
            "ok": True,
            "needs_manager_review": True,
            "review_reasons": list(validation.blocking)
            + list(meta.get("quality_flags") or [])
            + uncertain_questions,
            "quote_id": quote_id,
            "zone": zone_type,
            "confidence": confidence,
            "total_width_mm": int(meta.get("total_width_mm") or 0),
            "doors": int(meta.get("door_count") or 0),
            "drawers": int(meta.get("drawer_count") or 0),
            "modules": [_module_row(module) for module in modules],
            "sales_rows": recognition_modules_to_sales_rows(module_dicts),
            "totals": {
                "cost_price": (
                    round(result.cost_breakdown.cost_price) if result else 0
                ),
                "subtotal": (
                    round(result.cost_breakdown.subtotal) if result else 0
                ),
                "final_cash": (
                    round(result.cost_breakdown.final_cash) if result else 0
                ),
                "final_noncash": round(result.total_noncash) if result else 0,
            },
            "flags": flags,
            "questions": validation.questions,
            "validation": validation.as_dict(),
            "can_issue_kp": False,
            "missing_prices": (
                list(result.missing_prices or []) if result else []
            ),
        "quality_score": meta.get("quality_score"),
        "project_id": project_id,
        "page_index": page_index,
        "pages_total": pages_total,
        **diagnostics,
        }

    materials, hardware = default_materials()
    result = calculate_full_cost(
        module_dicts,
        materials,
        hardware,
        [],
        zone_type=zone_type,
        price_book=load_price_book_sync(DB_PATH),
        settings=load_default_policy_sync(),
    )
    quote = quote_from_result(result, reason="web", price_catalog=_price_catalog_snapshot())
    quote_id = uuid.uuid4().hex
    await _put_quote(
        quote_id,
        {
            "quote": quote,
            "modules": module_dicts,
            "validation": validation.as_dict(),
            "zone": zone_type,
            "image": str(image_path),
            "project_id": project_id,
            "page_index": page_index,
            "owner": owner,
        },
    )
    await save_web_quote_version(
        quote_id,
        {
            "quote": quote,
            "modules": module_dicts,
            "validation": validation.as_dict(),
        },
        reason="initial",
    )

    breakdown = result.cost_breakdown
    flags = list(meta.get("quality_flags") or []) + list(validation.warnings)
    corridor = check_price_corridor(
        float(breakdown.final_cash),
        str(zone_type or "Прочее"),
    )
    if corridor.get("ok") is False:
        flags.append(f"Цена вне коридора 22 КП: {corridor['reason']}")
    can_issue = (
        bool(result.can_issue_kp)
        and str(confidence).lower() != "low"
        and not bool(meta.get("critical"))
    )
    if meta.get("critical"):
        flags.append("критическое противоречие состава — автоматическая выдача КП запрещена")
    payload: dict[str, Any] = {
        "ok": True,
        "quote_id": quote_id,
        "zone": zone_type,
        "confidence": confidence,
        "total_width_mm": int(meta.get("total_width_mm") or 0)
        or sum(row["width"] for row in (_module_row(m) for m in modules)),
        "doors": int(meta.get("door_count") or 0),
        "drawers": int(meta.get("drawer_count") or 0),
        "modules": [_module_row(module) for module in modules],
        "sales_rows": recognition_modules_to_sales_rows(module_dicts),
        "totals": {
            "cost_price": round(breakdown.cost_price),
            "subtotal": round(breakdown.subtotal),
            "final_cash": round(breakdown.final_cash),
            "final_noncash": round(result.total_noncash),
        },
        "flags": flags,
        "quality_score": meta.get("quality_score"),
        "can_issue_kp": can_issue,
        "missing_prices": list(result.missing_prices or []),
        "validation": validation.as_dict(),
    }
    if project_id:
        payload["project_id"] = project_id
        payload["page_index"] = page_index
        payload["pages_total"] = pages_total
    payload.update(diagnostics)
    return payload


@app.post("/api/projects/{project_id}/analyze")
async def analyze_project_page(
    project_id: str,
    request: Request,
    payload: dict = Body(default={}),  # noqa: B008
) -> JSONResponse:
    """Распознать выбранную страницу импортированного проекта."""
    _check_recognition_rate(request)
    service = ProjectImportService(PROJECTS_DIR)
    project = service.store.load(project_id)
    if project is None:
        raise HTTPException(404, "Проект не найден")
    try:
        page_index = int(payload.get("page_index") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "page_index должен быть числом") from exc
    if page_index < 0 or page_index >= len(project.pages):
        raise HTTPException(404, "Страница не найдена")
    try:
        page = await asyncio.to_thread(service.ensure_page_image, project_id, page_index)
    except ProjectImportError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not page.image_path:
        raise HTTPException(
            400,
            "Страница не отрендерена. Загрузите PDF заново или выберите другую страницу",
        )
    manager = require_manager(request)
    force = bool(payload.get("force", False))
    budget_base = Path(project.storage_dir)
    operation_key = (
        f"analyze:page:{page_index}:{image_key(Path(page.image_path))}"
    )
    try:
        reservation = reserve_budget(
            budget_base,
            f"project:{project_id}",
            operation_key,
            limit=int(settings.recognition_paid_requests_limit),
            units=1,
            block_completed=not force,
            metadata={
                "kind": "analyze",
                "project_id": project_id,
                "page_index": page_index,
                "manager": manager.id,
            },
        )
    except RecognitionBudgetError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    source_document = next(
        (
            Path(item) for item in project.source_files
            if Path(item).is_file()
        ),
        None,
    )
    try:
        data = await _analyze_image_path(
            Path(page.image_path),
            owner=manager.id,
            project_id=project_id,
            page_index=page_index,
            pages_total=len(project.pages),
            source_document=source_document,
            original_name=project.original_filename,
        )
    except Exception:
        complete_budget(reservation, success=False, requests=0)
        raise
    complete_budget(
        reservation,
        success=True,
        requests=1,
        trace_id=data.get("diagnostics_run_id"),
    )
    if data.get("ok"):
        project.status = (
            "NEEDS_REVIEW" if data.get("needs_manager_review") else "CALCULATED"
        )
        service.store.save_manifest(project)
        await set_project_status(project_id, project.status)
        data["project_status"] = project.status
    return JSONResponse(data)


async def _analyze_experimental_image_path(
    image_path: Path,
    *,
    mode: str,
    domain: str,
    owner: str = "",
    view_bbox: list[float] | None = None,
) -> dict[str, Any]:
    """Экспериментальный Web-контур: structured или two_pass."""
    if mode == "two_pass":
        input_path = image_path
        if view_bbox:
            input_path = crop_view(
                image_path, view_bbox,
                OUT_DIR / f"{uuid.uuid4().hex}_view.jpg",
            )
        trace = await asyncio.to_thread(
            run_two_pass,
            input_path,
            model=PRIMARY_MODEL,
            domain=domain,
        )
        raw = trace["merged"]
        if view_bbox:
            with Image.open(image_path) as image:
                page_size = image.size
            raw = map_prediction_to_page(
                raw, view_bbox, page_size
            )
    else:
        if view_bbox:
            result = await asyncio.to_thread(
                analyze_view,
                image_path, view_bbox,
                crop_path=OUT_DIR / f"{uuid.uuid4().hex}_view.jpg",
                domain=domain,
            )
            raw = result["result"]
        else:
            result = await asyncio.to_thread(
                analyze_structured,
                image_path,
                domain=domain,
            )
            raw = result["result"]
    raw = await asyncio.to_thread(
        refine_prediction, raw, image_path
    )
    modules = to_legacy_modules(raw)
    validation = validate_modules(
        modules,
        confidence=str(raw.get("confidence") or "low"),
        meta={"total_width_mm": raw.get("total_width_mm")},
        source_type="vision",
    )
    materials, hardware = default_materials()
    quote_id = uuid.uuid4().hex
    await _put_quote(quote_id, {
        "quote": {},
        "modules": modules,
        "materials": materials,
        "hardware": hardware,
        "validation": validation.as_dict(),
        "zone": str(raw.get("zone_type") or "Кухня"),
        "image": str(image_path),
        "owner": owner,
        "needs_manager_review": True,
        "structured_result": raw,
        "recognition_mode": mode,
    })
    rows = []
    for module in modules:
        facades = module.get("facades") or {}
        drawers = module.get("drawers") or {}
        rows.append({
            "type": TYPE_LABELS.get(
                str(module.get("type")), str(module.get("type"))
            ),
            "type_key": module.get("type"),
            "width": int(module.get("width") or 0),
            "depth": int(module.get("depth") or 0),
            "height": int(module.get("height") or 0),
            "quantity": int(module.get("quantity") or 1),
            "doors": int(facades.get("count") or 0),
            "drawers": int(drawers.get("count") or 0),
            "shelves": int(module.get("shelves") or 0),
            "niches": module.get("niches"),
            "needs_confirmation": True,
            "uncertain_fields": module.get("uncertain_fields") or [],
        })
    return {
        "ok": True,
        "mode": mode,
        "quote_id": quote_id,
        "needs_manager_review": True,
        "zone": raw.get("zone_type"),
        "confidence": raw.get("confidence"),
        "total_width_mm": raw.get("total_width_mm"),
        "doors": sum(row["doors"] for row in rows),
        "drawers": sum(row["drawers"] for row in rows),
        "modules": rows,
        "structured": raw,
        "flags": list(validation.blocking) + list(validation.questions),
        "validation": validation.as_dict(),
        "can_issue_kp": False,
    }


@app.post("/api/analyze")
async def analyze(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    mode: str = Form(""),
    domain: str = Form("drawing"),
    view_bbox: str = Form(""),
) -> JSONResponse:
    """Принять изображение, распознать состав и посчитать смету (старый путь)."""
    _check_recognition_rate(request)
    suffix = Path(file.filename or "upload.jpg").suffix.lower() or ".jpg"
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
        raise HTTPException(400, "Поддерживаются изображения: JPG, PNG, WEBP, BMP")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = OUT_DIR / f"{uuid.uuid4().hex}{suffix}"
    payload = await _read_upload_limited(
        file, max_mb=settings.import_max_image_mb, label="изображение"
    )
    try:
        temp_path.write_bytes(payload)
    except OSError as exc:
        raise HTTPException(500, f"Не удалось сохранить файл: {exc}") from exc

    image_digest = hashlib.sha256(payload).hexdigest()[:24]
    if image_digest in _ACTIVE_ANALYSES:
        raise HTTPException(
            409, "Это изображение уже распознаётся; дождитесь результата"
        )
    _ACTIVE_ANALYSES.add(image_digest)
    try:
        selected_mode = (
            mode or settings.recognition_web_mode or "default"
        ).strip().lower()
        parsed_view: list[float] | None = None
        if view_bbox.strip():
            try:
                parsed_view = [
                    float(value)
                    for value in view_bbox.replace(";", ",").split(",")
                ]
            except ValueError as exc:
                raise HTTPException(
                    400, "view_bbox должен быть x,y,w,h в пикселях"
                ) from exc
            if (
                len(parsed_view) != 4
                or parsed_view[2] <= 0
                or parsed_view[3] <= 0
            ):
                raise HTTPException(
                    400, "view_bbox должен быть x,y,w,h в пикселях"
                )
        if selected_mode in {"structured", "two_pass", "hybrid"}:
            data = await _analyze_experimental_image_path(
                temp_path,
                mode=selected_mode,
                domain=domain,
                owner=require_manager(request).id,
                view_bbox=parsed_view,
            )
        else:
            data = await _analyze_image_path(
                temp_path,
                owner=require_manager(request).id,
            )
        return JSONResponse(data)
    finally:
        _ACTIVE_ANALYSES.discard(image_digest)



@app.get("/api/quotes/{quote_id}/versions")
async def quote_versions(quote_id: str, request: Request) -> JSONResponse:
    """История редакций состава для веб-расчёта."""
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден")
    _require_quote_owner(request, data)
    return JSONResponse({"versions": await list_web_quote_versions(quote_id)})


@app.get("/api/quotes/{quote_id}/approval")
async def quote_approval(quote_id: str, request: Request) -> JSONResponse:
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден")
    _require_quote_owner(request, data)
    approval = (data.get("quote") or {}).get("approval") or {}
    return JSONResponse({"approval": approval, "approved": bool(approval)})


@app.post("/api/quotes/{quote_id}/approve")
async def approve_quote(
    quote_id: str,
    request: Request,
    payload: dict = Body(default={}),  # noqa: B008
) -> JSONResponse:
    """Подтвердить смету и зафиксировать варианты КП (fail-closed).

    Утверждение невозможно, если смета не прошла каноническую проверку:
    строка без цены, дубль, расхождение суммы строк с итогом или
    неутверждённая финансовая политика. Вместе с утверждением сохраняются
    варианты КП, опции и скидка — КП будет собрано ровно из них.
    """
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден")
    _require_quote_owner(request, data)
    approved_by = require_manager(request).id
    try:
        approval = build_approval(
            data,
            quote_id,
            approved_by=approved_by,
            options=payload.get("options"),
            discount=payload.get("discount") or 0,
            policy=load_default_policy_sync(),
        )
    except ApprovalError as exc:
        return JSONResponse(exc.as_dict(), status_code=exc.status_code)

    data.setdefault("quote", {})["approval"] = approval
    # Аудит: чем подтверждено (токен/локальный режим) и откуда пришёл запрос.
    approval["auth_method"] = (
        "token" if settings.manager_tokens else "local"
    )
    approval["client_ip"] = request.client.host if request.client else ""
    await _put_quote(quote_id, data)
    await save_web_quote_version(
        quote_id,
        {
            "quote": data["quote"],
            "modules": data.get("modules") or [],
            "validation": data.get("validation") or {},
        },
        reason="approved",
        created_by=approved_by,
    )
    return JSONResponse(
        {
            "ok": True,
            "approval": {
                key: approval[key]
                for key in (
                    "approved_by",
                    "approved_at",
                    "quote_hash",
                    "policy_version",
                    "options",
                    "discount_percent",
                )
            },
            "variants": [
                {
                    "id": row.get("id"),
                    "tier": row.get("tier"),
                    "name": row.get("name"),
                    "final_cash": row.get("final_cash"),
                    "final_noncash": row.get("final_noncash"),
                }
                for row in approval["variants"]
            ],
        }
    )


@app.get("/api/excel/{quote_id}")
async def excel(quote_id: str, request: Request) -> FileResponse:
    """Excel из снимка расчёта — тот же путь, что у бота."""
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден — распознайте заново")
    _require_quote_owner(request, data)
    quote = data["quote"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    output = OUT_DIR / f"расчёт-{quote_id}.xlsx"
    fill_template_from_quote(quote, str(TEMPLATE), str(output))
    return FileResponse(
        output,
        filename="Расчёт.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _company_block() -> dict:
    """Шапка КП: название, слоган, реквизиты, контакты."""
    return {
        "name": "ПРОМЕБЕЛЬ",
        "tagline": "качество и индивидуальность",
        "phone": settings.company_phone,
        "email": settings.company_email,
        "address": settings.company_address,
        "logo_path": (ROOT / settings.company_logo_path) if settings.company_logo_path else None,
        "requisites": [
            settings.company_legal_name,
            settings.company_legal_address,
            f"ИНН {settings.company_inn}",
            f"р/с {settings.company_account}",
            f"Банк {settings.company_bank}",
            f"БИК {settings.company_bik}",
            f"кор/с {settings.company_kor_account}",
        ],
    }


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@app.post("/api/kp/{quote_id}")
async def kp_docx(
    quote_id: str,
    request: Request,
    payload: str = Form("{}"),
    images: list[UploadFile] = File(default=[]),  # noqa: B008 — идиома FastAPI
) -> FileResponse:
    """Собрать КП в DOCX: варианты, опции и картинки мебели из проекта."""
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден — распознайте заново")
    _require_quote_owner(request, data)
    try:
        payload_data = json.loads(payload or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"Некорректные параметры КП: {exc}") from exc

    names = payload_data.get("variants") or ["Стандарт", "Премиум", "VIP"]
    discount = payload_data.get("discount") or 0
    try:
        # Не пересчитываем КП по живому прайсу: берём утверждённый снимок.
        variants = approved_variants(
            data,
            quote_id,
            names=list(names),
            options=payload_data.get("options"),
            discount=discount,
        )
    except ApprovalError as exc:
        return JSONResponse(exc.as_dict(), status_code=exc.status_code)

    options = (data.get("quote") or {}).get("approval", {}).get("options") or {}
    client = str(payload_data.get("client") or "")
    validity_days = int(
        payload_data.get("validity_days") or settings.company_kp_validity_days
    )
    if not 1 <= validity_days <= 90:
        raise HTTPException(400, "Срок действия КП должен быть от 1 до 90 дней")
    with_image = bool(payload_data.get("image", False))

    gallery: list[str] = []
    if images:
        images_dir = OUT_DIR / f"images-{quote_id}"
        images_dir.mkdir(parents=True, exist_ok=True)
        for index, upload in enumerate(images[:6], start=1):
            suffix = Path(upload.filename or "photo.jpg").suffix.lower()
            if suffix not in IMAGE_SUFFIXES:
                continue
            target = images_dir / f"{index:02}{suffix}"
            target.write_bytes(
                await _read_upload_limited(
                    upload, max_mb=settings.import_max_image_mb, label="фото"
                )
            )
            gallery.append(str(target))

    options_text = []
    if options.get("led"):
        options_text.append("Светодиодная подсветка рабочих зон")
    if options.get("gola"):
        options_text.append("Профиль GOLA вместо ручек")
    if options.get("accessories"):
        options_text.append("Внутреннее наполнение: сушка, лоток, поддон")

    conditions = commercial_conditions(validity_days)

    today = date.today()
    document = build_kp_docx(
        variants=variants,
        company=_company_block(),
        kp_date=today,
        valid_until=today + timedelta(days=validity_days),
        client=client,
        options_text=options_text,
        conditions=conditions,
        image_path=data.get("image") if with_image else None,
        images=gallery,
    )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    output = OUT_DIR / f"КП-{quote_id}.docx"
    output.write_bytes(document)
    return FileResponse(
        output,
        filename="Коммерческое предложение.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


ALLOWED_TYPES = MODULE_TYPES

# Категории прайса, допустимые для каждого вида выбора. Цены НЕ принимаются
# из тела запроса: редактор присылает id позиции, цена берётся из БД.
SELECTION_CATEGORIES = {
    "ldsp": ("ЛДСП",),
    "edge": ("Кромка",),
    "facades": ("Фасады", "МДФ плиты", "МДФ", "ЭФТРИ ПВХ", "Алюминиевый фасад"),
    "hinges": ("Петли",),
    "drawers": ("Ящики",),
    "handles": ("Ручки",),
}


def _resolve_price_selection(kind: str, raw: Any) -> Any:
    """Выбор материала по id из прайса; цена и единица — только из БД."""
    if raw is None:
        return None
    if isinstance(raw, list):
        return [_resolve_price_selection(kind, item) for item in raw]
    if not isinstance(raw, dict):
        raise HTTPException(400, f"Выбор «{kind}» должен быть объектом")
    item_id = raw.get("id")
    if not isinstance(item_id, int):
        raise HTTPException(
            400,
            f"Материал «{kind}»: выберите позицию прайса (поле id), "
            "цена из запроса не принимается",
        )
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            "select id, sku, name, category, unit_price, price_unit, "
            "thickness_mm, brand, sheet_width_mm, sheet_height_mm "
            "from price_items where id=? and is_active=1",
            (item_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise HTTPException(400, f"Материал «{kind}»: позиция {item_id} не найдена в прайсе")
    allowed = SELECTION_CATEGORIES.get(kind, ())
    if allowed and row["category"] not in allowed:
        raise HTTPException(
            400,
            f"Материал «{kind}»: позиция {item_id} имеет категорию "
            f"«{row['category']}», ожидалась {', '.join(allowed)}",
        )
    return {
        "id": row["id"],
        "sku": row["sku"] or "",
        "name": row["name"],
        "category": row["category"],
        "price": row["unit_price"],
        "price_unit": row["price_unit"],
        "thickness_mm": row["thickness_mm"],
        "brand": row["brand"],
        "sheet_width_mm": row["sheet_width_mm"],
        "sheet_height_mm": row["sheet_height_mm"],
    }


def _resolve_selections(payload: Any, label: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(400, f"{label} должны быть объектом")
    resolved: dict[str, Any] = {}
    for kind, raw in payload.items():
        if kind not in SELECTION_CATEGORIES:
            raise HTTPException(400, f"{label}: неизвестный вид позиции «{kind}»")
        value = _resolve_price_selection(kind, raw)
        if value is not None:
            resolved[kind] = value
    return resolved


@app.post("/api/kp-pdf/{quote_id}")
async def kp_pdf(
    quote_id: str,
    request: Request,
    payload: str = Form("{}"),
    images: list[UploadFile] = File(default=[]),  # noqa: B008
) -> FileResponse:
    """Фирменный PDF из того же снимка и вариантов, что DOCX."""
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден — распознайте заново")
    _require_quote_owner(request, data)
    try:
        payload_data = json.loads(payload or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"Некорректные параметры КП: {exc}") from exc

    names = payload_data.get("variants") or ["Стандарт", "Премиум", "VIP"]
    try:
        variants = approved_variants(
            data,
            quote_id,
            names=list(names),
            options=payload_data.get("options"),
            discount=payload_data.get("discount") or 0,
        )
    except ApprovalError as exc:
        return JSONResponse(exc.as_dict(), status_code=exc.status_code)
    options = (data.get("quote") or {}).get("approval", {}).get("options") or {}
    validity_days = int(
        payload_data.get("validity_days") or settings.company_kp_validity_days
    )
    if not 1 <= validity_days <= 90:
        raise HTTPException(400, "Срок действия КП должен быть от 1 до 90 дней")

    gallery: list[str] = []
    if images:
        images_dir = OUT_DIR / f"pdf-images-{quote_id}"
        images_dir.mkdir(parents=True, exist_ok=True)
        for index, upload in enumerate(images[:6], start=1):
            suffix = Path(upload.filename or "photo.jpg").suffix.lower()
            if suffix not in IMAGE_SUFFIXES:
                continue
            target = images_dir / f"{index:02}{suffix}"
            target.write_bytes(
                await _read_upload_limited(
                    upload, max_mb=settings.import_max_image_mb, label="фото"
                )
            )
            gallery.append(str(target))

    options_text = []
    if options.get("led"):
        options_text.append("Светодиодная подсветка рабочих зон")
    if options.get("gola"):
        options_text.append("Профиль GOLA")
    if options.get("accessories"):
        options_text.append("Наполнение: сушка, лоток, поддон")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    output = OUT_DIR / f"КП-{quote_id}.pdf"
    build_kp_pdf(
        output,
        client=str(payload_data.get("client") or ""),
        variants=variants,
        company=_company_block(),
        validity_days=int(
            payload_data.get("validity_days") or settings.company_kp_validity_days
        ),
        options_text=options_text,
        images=gallery,
    )
    return FileResponse(output, filename="Коммерческое предложение.pdf",
                        media_type="application/pdf")


def _validate_modules(modules: Any) -> list[dict]:
    """Проверить и типизировать состав, который менеджер правит в редакторе.

    Используется версионированная схема `app.domain.module_schema`: она
    проверяет размеры и сохраняет ВСЕ поля модуля (полки, перегородки, цоколь,
    тип фасада, способ открывания, кромку по торцам, провенанс). Раньше
    редактор молча терял их, и повторный расчёт менял смету.
    """
    if not isinstance(modules, list) or not modules:
        raise HTTPException(400, "Состав пустой — добавьте хотя бы один модуль")

    cleaned: list[dict] = []
    for index, module in enumerate(modules, start=1):
        try:
            spec = module_spec_from_dict(module, index=index, source="manager")
        except ModuleSchemaError as exc:
            raise HTTPException(400, str(exc)) from exc
        cleaned.append(spec.to_legacy_dict())
    return cleaned


@app.post("/api/recalc/{quote_id}")
async def recalc(quote_id: str, request: Request, payload: dict = Body(default={})) -> JSONResponse:  # noqa: B008
    """Пересчитать смету по составу, отредактированному в вебе."""
    data = await _get_quote(quote_id)
    if not data:
        raise HTTPException(404, "Расчёт не найден — распознайте заново")
    _require_quote_owner(request, data)

    modules = _validate_modules(payload.get("modules"))
    raw_structured = (
        (data.get("structured_result") or {}).get("modules") or []
    )
    corrections = (
        corrections_from_structured(raw_structured, modules)
        if raw_structured
        else diff_modules(list(data.get("modules") or []), modules)
    )
    default_materials_, default_hardware = default_materials()
    # Цены из тела запроса не принимаются: только id позиции прайса.
    materials = (
        _resolve_selections(payload.get("materials"), "Материалы")
        if payload.get("materials") is not None
        else default_materials_
    )
    hardware = (
        _resolve_selections(payload.get("hardware"), "Фурнитура")
        if payload.get("hardware") is not None
        else default_hardware
    )
    result = calculate_full_cost(
        modules, materials, hardware, [], zone_type=data.get("zone"),
        price_book=load_price_book_sync(DB_PATH),
        settings=load_default_policy_sync(),
    )
    breakdown = result.cost_breakdown

    # Обновляем снимок: Excel и КП должны взять исправленный состав.
    # Правка состава аннулирует прежнее утверждение: цена и варианты КП
    # пересчитываются, подтверждать нужно заново (fail-closed).
    data["modules"] = modules
    data["last_corrections"] = corrections
    history = list(data.get("corrections_history") or [])
    history.append(corrections)
    data["corrections_history"] = history[-20:]
    data["materials"] = materials
    data["hardware"] = hardware
    data["quote"] = quote_from_result(
        result, reason="web-edit", price_catalog=_price_catalog_snapshot()
    )
    data.pop("approval", None)
    data["validation"] = validate_modules(
        modules,
        confidence="high",
        source_type="manual",
    ).as_dict()
    await _put_quote(quote_id, data)
    await save_web_quote_version(
        quote_id,
        {
            "quote": data["quote"],
            "modules": modules,
            "validation": data["validation"],
        },
        reason="web-edit",
        created_by="manager",
    )

    doors = sum(module["facades"]["count"] * module["quantity"] for module in modules)
    drawers = sum(module["drawers"]["count"] * module["quantity"] for module in modules)
    rows = []
    for module in modules:
        facades = module.get("facades") or {}
        module_drawers = module.get("drawers") or {}
        rows.append({
            "type": TYPE_LABELS.get(module["type"], module["type"]),
            "type_key": module["type"],
            "width": module["width"],
            "depth": module["depth"],
            "height": module["height"],
            "quantity": module["quantity"],
            "doors": int(facades.get("count") or 0),
            "drawers": int(module_drawers.get("count") or 0),
        })
    module_details = []
    for index, (module, module_bom) in enumerate(zip(modules, result.bom), start=1):
        parts = []
        edge_mm = 0.0
        for part in getattr(module_bom, "parts", []):
            parts.append(
                {
                    "name": part.name,
                    "width_mm": round(float(part.width_mm), 1),
                    "height_mm": round(float(part.height_mm), 1),
                    "thickness_mm": round(float(part.thickness_mm), 1),
                    "quantity": int(part.quantity),
                }
            )
            edge_mm += sum(
                float(operation.length_mm)
                for operation in getattr(part, "edge_operations", [])
            )
        module_details.append(
            {
                "index": index,
                "type": module["type"],
                "template_key": module.get("template_key"),
                "parts": parts,
                "edge_m": round(edge_mm / 1000, 3),
            }
        )
    return JSONResponse({
        "ok": True,
        "modules": rows,
        "module_details": module_details,
        "doors": doors,
        "drawers": drawers,
        "total_width_mm": sum(module["width"] for module in modules if module["type"] != "upper_base"),
        "totals": {
            "cost_price": round(breakdown.cost_price),
            "subtotal": round(breakdown.subtotal),
            "final_cash": round(breakdown.final_cash),
            "final_noncash": round(result.total_noncash),
        },
        "can_issue_kp": bool(result.can_issue_kp),
        "missing_prices": list(result.missing_prices or []),
        "validation": data["validation"],
        "corrections": corrections,
    })


INDEX_HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>ПРО МЕБЕЛЬ — расчёт по чертежу</title>
<style>
  :root {
    color-scheme: light;
    --bg:#f7f3ec; --surface:rgba(255,253,249,.86); --surface-2:rgba(255,255,255,.62);
    --line:rgba(126,97,55,.18); --gold:#b28545; --gold-2:#8a632c;
    --ink:#211b14; --muted:#776e62; --danger:#b3261e;
    --shadow:0 24px 64px rgba(91,68,35,.12); --radius:18px;
  }
  * { box-sizing:border-box; }
  html { scroll-behavior:smooth; }
  body {
    margin:0; font-family:"Segoe UI", system-ui, sans-serif; color:var(--ink); min-height:100vh;
    background:
      radial-gradient(1100px 600px at 78% -10%, rgba(216,181,115,.34), transparent 62%),
      radial-gradient(900px 520px at 0% 100%, rgba(196,146,120,.18), transparent 58%),
      linear-gradient(135deg,#fbf8f2,#f2ebe0 55%,#faf5ec);
    background-size:180% 180%; animation:bgDrift 24s ease-in-out infinite;
  }
  a { color:var(--gold-2); }
  .topbar {
    position:sticky; top:0; z-index:50; display:flex; flex-wrap:wrap; gap:16px;
    align-items:center; justify-content:space-between; padding:16px 30px;
    background:rgba(255,252,246,.82); backdrop-filter:blur(18px);
    border-bottom:1px solid var(--line);
  }
  .brand { display:flex; align-items:center; gap:13px; text-decoration:none; color:var(--ink); }
  .brand-mark {
    width:42px; height:42px; display:grid; place-items:center; border-radius:12px;
    background:linear-gradient(135deg,#e9cc98,#b28545); color:#2a1c0b;
    font-family:Georgia,"Times New Roman",serif; font-weight:700; letter-spacing:.04em;
    box-shadow:0 8px 24px rgba(216,181,115,.22);
  }
  .brand-name {
    display:block; font-family:Georgia,"Times New Roman",serif; font-size:19px;
    letter-spacing:.18em; line-height:1.1;
  }
  .brand-sub {
    display:block; margin-top:4px; color:var(--muted); font-size:10px;
    letter-spacing:.18em; text-transform:uppercase;
  }
  nav { display:flex; flex-wrap:wrap; gap:7px; }
  nav a {
    color:var(--muted); text-decoration:none; font-size:13px; padding:9px 14px;
    border-radius:999px; border:1px solid transparent; transition:.2s ease;
  }
  nav a { transition:transform .2s ease, background .2s ease, color .2s ease; }
  nav a:hover { color:var(--gold-2); background:rgba(178,133,69,.10); transform:translateY(-1px); }
  nav a.active {
    color:#fdf6e8; font-weight:600; border-color:rgba(255,255,255,.25);
    background:linear-gradient(135deg,#2f2418,#4a3823);
  }
  main { max-width:1120px; margin:0 auto; padding:38px 22px 80px; }
  .hero { max-width:780px; }
  .hero .eyebrow {
    color:var(--gold); font-size:11px; letter-spacing:.22em; text-transform:uppercase;
  }
  .hero h2 {
    font-family:Georgia,"Times New Roman",serif; font-weight:500;
    font-size:clamp(30px, 4.2vw, 52px); line-height:1.06; margin:12px 0 16px;
  }
  .hero p { margin:0; color:var(--muted); font-size:15px; line-height:1.68; }
  .drop {
    margin-top:28px; padding:44px 28px; text-align:center; cursor:pointer;
    border:1.5px dashed rgba(178,133,69,.50); border-radius:24px;
    background:linear-gradient(145deg, rgba(255,255,255,.74), rgba(255,250,241,.48));
    box-shadow:inset 0 0 80px rgba(216,181,115,.08); transition:.25s ease;
  }
  .drop:hover, .drop.hover {
    border-color:var(--gold); transform:translateY(-3px);
    background:linear-gradient(145deg, rgba(255,250,238,.98), rgba(247,237,217,.72));
    box-shadow:inset 0 0 90px rgba(216,181,115,.14), 0 22px 48px rgba(122,86,38,.12);
  }
  .drop-icon {
    width:56px; height:56px; margin:0 auto 14px; display:grid; place-items:center;
    border-radius:50%; border:1px solid var(--line); color:var(--gold-2);
    font-size:26px; background:rgba(216,181,115,.16);
    animation:floatIcon 3.2s ease-in-out infinite; transition:transform .3s ease;
  }
  .drop:hover .drop-icon { transform:rotate(90deg) scale(1.06); }
  .drop p { margin:7px 0; color:var(--muted); }
  .drop strong {
    font-family:Georgia,"Times New Roman",serif; font-size:clamp(21px, 2.6vw, 28px);
    font-weight:500; color:var(--ink);
  }
  .drop-note {
    margin:14px 2px 0; color:var(--muted); font-size:12px; line-height:1.6;
  }
  .drop-note b { color:var(--gold-2); font-weight:600; }
  .tools {
    display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr));
    gap:16px; margin-top:24px;
  }
  .tool {
    display:flex; flex-direction:column; gap:9px; padding:22px; text-decoration:none;
    color:var(--ink); border:1px solid var(--line); border-radius:18px;
    background:linear-gradient(160deg, rgba(255,255,255,.78), rgba(255,250,241,.50));
    transition:transform .25s ease, border-color .25s ease, box-shadow .25s ease;
  }
  .tool:hover {
    transform:translateY(-5px); border-color:rgba(178,133,69,.55);
    box-shadow:0 26px 52px rgba(91,68,35,.14);
  }
  .tool-kicker { color:var(--gold); font-size:10px; letter-spacing:.18em; text-transform:uppercase; }
  .tool h3 {
    margin:0; font-family:Georgia,"Times New Roman",serif; font-weight:500; font-size:21px;
  }
  .tool p { margin:0; color:var(--muted); font-size:13px; line-height:1.58; }
  .tool-arrow {
    margin-top:auto; padding-top:8px; color:var(--gold-2); font-size:13px;
    transition:transform .25s ease;
  }
  .tool:hover .tool-arrow { transform:translateX(5px); }
  .hidden { display:none !important; }
  .spinner {
    width:22px; height:22px; border:3px solid rgba(178,133,69,.22);
    border-top-color:var(--gold); border-radius:50%; animation:spin .8s linear infinite;
    display:inline-block; vertical-align:middle; margin-right:10px;
  }
  @keyframes spin { to { transform:rotate(360deg); } }
  .card {
    background:var(--surface); border:1px solid var(--line); border-radius:var(--radius);
    padding:22px 24px; margin-top:20px; box-shadow:var(--shadow);
    backdrop-filter:blur(12px);
  }
  .cards { display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:12px; }
  .kpi {
    background:var(--surface-2); border:1px solid rgba(126,97,55,.12);
    border-radius:12px; padding:14px 16px;
  }
  .kpi b { display:block; font-size:22px; margin-top:5px; color:var(--gold-2); }
  .kpi span { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.12em; }
  h3 { font-family:Georgia,"Times New Roman",serif; font-weight:500; }
  table { width:100%; border-collapse:collapse; margin-top:14px; font-size:14px; }
  th, td { text-align:left; padding:9px 10px; border-bottom:1px solid rgba(126,97,55,.12); }
  th {
    color:var(--gold); font-weight:600; font-size:11px; text-transform:uppercase;
    letter-spacing:.12em;
  }
  td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; }
  .flag {
    background:rgba(216,181,115,.16); border-left:3px solid var(--gold);
    padding:10px 14px; border-radius:8px; margin-top:10px; font-size:14px;
  }
  .button {
    display:inline-block; margin-top:16px; margin-right:10px; padding:11px 20px;
    background:linear-gradient(135deg,#e9cc98,#b28545); color:#24170a; border:0;
    border-radius:999px; font-size:14px; font-weight:600; cursor:pointer;
    text-decoration:none; box-shadow:0 10px 24px rgba(150,108,52,.18);
    transition:transform .2s ease, box-shadow .2s ease, filter .2s ease;
  }
  .button:hover { filter:brightness(1.04); transform:translateY(-2px); box-shadow:0 14px 30px rgba(150,108,52,.24); }
  .button:active { transform:translateY(0) scale(.98); }
  .button.secondary {
    background:rgba(255,255,255,.72); color:var(--ink);
    border:1px solid var(--line); box-shadow:none;
  }
  input, select, textarea {
    background:rgba(255,255,255,.90) !important; color:var(--ink) !important;
    border:1px solid rgba(126,97,55,.26) !important; border-radius:10px;
    padding:8px 10px; font:inherit;
  }
  input::placeholder, textarea::placeholder { color:#a39786; }
  input:focus, select:focus, textarea:focus {
    outline:none; border-color:var(--gold) !important;
    box-shadow:0 0 0 3px rgba(178,133,69,.16);
  }
  input[type=checkbox] { width:auto !important; accent-color:var(--gold); }
  select option { background:#fffdf9; color:var(--ink); }
  .error {
    background:rgba(179,38,30,.08); border-left:3px solid var(--danger);
    padding:12px 16px; border-radius:8px; margin-top:16px; color:#8a1f18;
  }
  .muted { color:var(--muted); font-size:13px; }
  .pages {
    display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr));
    gap:12px; margin-top:12px;
  }
  .page-button {
    border:1px solid var(--line); background:var(--surface-2); border-radius:12px;
    padding:8px; cursor:pointer; text-align:left; color:var(--ink);
  }
  .page-button:hover { border-color:var(--gold); }
  .page-button img {
    width:100%; height:110px; object-fit:contain; background:#f6f0e6;
    border-radius:8px; display:block;
  }
  .page-button span { display:block; margin-top:6px; font-size:12px; color:var(--muted); }
  .page-meta { display:grid; grid-template-columns:1fr; gap:4px; margin-top:6px; }
  .page-meta input, .page-meta select {
    width:100%; box-sizing:border-box; padding:4px 6px; font-size:12px;
  }
  .cell-input { min-width:64px; }
  .row-remove { border:0; background:none; cursor:pointer; color:var(--danger); }
  @keyframes bgDrift {
    0%,100% { background-position:0% 50%; }
    50% { background-position:100% 50%; }
  }
  @keyframes floatIcon {
    0%,100% { transform:translateY(0); }
    50% { transform:translateY(-4px); }
  }
  @keyframes riseIn {
    from { opacity:0; transform:translateY(16px); }
    to { opacity:1; transform:translateY(0); }
  }
  .hero, .drop, .card, .pages-card, .tools { animation:riseIn .6s cubic-bezier(.2,.8,.2,1) both; }
  .drop { animation-delay:.06s; }
  .tools { animation-delay:.12s; }
  .tool:nth-child(1) { animation:riseIn .6s .16s cubic-bezier(.2,.8,.2,1) both; }
  .tool:nth-child(2) { animation:riseIn .6s .22s cubic-bezier(.2,.8,.2,1) both; }
  .tool:nth-child(3) { animation:riseIn .6s .28s cubic-bezier(.2,.8,.2,1) both; }
  @media (max-width:760px) {
    .topbar { padding:14px 16px; }
    .brand-sub { display:none; }
    main { padding:26px 16px 60px; }
    .drop { padding:32px 18px; }
  }
  @media (prefers-reduced-motion:reduce) {
    *, *::before, *::after { transition:none !important; animation:none !important; }
  }
</style>
</head>
<body>
<header class="topbar">
  <a class="brand" href="/">
    <span class="brand-mark">ПМ</span>
    <span><span class="brand-name">ПРО МЕБЕЛЬ</span><span class="brand-sub">корпусная мебель · расчёт и КП</span></span>
  </a>
  <nav>
    <a class="active" href="/">Главная</a>
    <a href="/sales">Ручной калькулятор</a>
    <a href="/recognition-workbench">Распознавание корпусов</a>
    <a href="/recognition-diagnostics">Диагностика распознавания</a>
  </nav>
</header>
<main>
  <section class="hero">
    <div class="eyebrow">Чертёж → состав → смета → КП</div>
    <h2>Мебель начинается с точного состава.</h2>
    <p>Загрузите чертёж или проект — система распознает корпуса, соберёт спецификацию и подготовит три варианта расчёта. Для ручного ввода откройте калькулятор.</p>
  </section>
  <div id="drop" class="drop">
    <div class="drop-icon">＋</div>
    <p><strong>Перетащите чертёж сюда</strong></p>
    <p>или нажмите, чтобы выбрать файл</p>
    <p class="muted">JPG, PNG, WEBP, BMP, PDF или выгрузка ПРО100</p>
    <input id="file" type="file" accept="image/*,.pdf,.sto,.txt" class="hidden">
  </div>
  <p class="drop-note">ПРО100: загрузите файл <b>.sto</b> — сервер сам откроет его в установленном ПРО100, выгрузит <b>«Список деталей»</b> и разберёт деталировку. Это может занять до минуты.</p>

  <section class="tools">
    <a class="tool" href="/sales">
      <span class="tool-kicker">Быстрый старт</span>
      <h3>Ручной калькулятор</h3>
      <p>Опишите заказ текстом или голосом либо задайте габариты — получите состав, три варианта стоимости, внутреннюю смету и КП.</p>
      <span class="tool-arrow">Открыть расчёт →</span>
    </a>
    <a class="tool" href="/recognition-workbench">
      <span class="tool-kicker">Проверка ИИ</span>
      <h3>Распознавание корпусов</h3>
      <p>Посмотрите, что модель увидела на листе, поправьте корпуса, содержимое и размеры и передайте состав в калькулятор.</p>
      <span class="tool-arrow">Открыть рабочий стол →</span>
    </a>
    <a class="tool" href="/recognition-diagnostics">
      <span class="tool-kicker">Для техдира</span>
      <h3>Диагностика распознавания</h3>
      <p>Журнал запусков: исходные изображения, промпты, сырые ответы модели и этапы обработки. Нужен для отладки, а не для расчёта.</p>
      <span class="tool-arrow">Открыть журнал →</span>
    </a>
  </section>

  <div id="status" class="card hidden"><span class="spinner"></span><span id="status-text">Распознаю…</span></div>
  <div id="error" class="error hidden"></div>

  <div id="pages-card" class="card hidden">
    <h3 id="pages-title" style="margin:0 0 4px;font-size:15px">Страницы проекта</h3>
    <p id="pages-hint" class="muted" style="margin:0"></p>
    <div id="pages" class="pages"></div>
  </div>

  <div id="pro100-card" class="card hidden">
    <h3 style="margin:0 0 4px;font-size:15px">Предварительное КП по модели ПРО100</h3>
    <p id="pro100-hint" class="muted" style="margin:0 0 10px"></p>
    <div id="pro100-summary" class="cards"></div>
    <div id="pro100-lines" style="margin-top:12px"></div>
    <div id="pro100-missing" class="muted" style="margin-top:10px"></div>
    <div id="pro100-actions" style="margin-top:12px"></div>
  </div>

  <div id="dimensions-card" class="card hidden">
    <h3 style="margin:0 0 4px;font-size:15px">Подтвердите общий габарит</h3>
    <p class="muted" style="margin:0 0 8px">
      Модель сохранила наблюдения, но на листе нет размерной линии.
      Укажите общую ширину, высоту и глубину — программа пересоберёт корпуса
      из сохранённых наблюдений без нового обращения к модели.
    </p>
    <div style="display:grid;grid-template-columns:repeat(3,minmax(120px,1fr));gap:10px">
      <label class="muted">Общая ширина, мм<br>
        <input id="dim_width" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Общая высота, мм<br>
        <input id="dim_height" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Глубина, мм<br>
        <input id="dim_depth" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
    </div>
    <p class="muted" style="margin:10px 0 4px">Привязки рядов — подтвердите отдельно, чтобы верхние витрины не получали высоту нижнего ряда:</p>
    <div style="display:grid;grid-template-columns:repeat(3,minmax(120px,1fr));gap:10px">
      <label class="muted">Ширина нижнего ряда, мм<br>
        <input id="row_lower_width" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Ширина верхнего ряда, мм<br>
        <input id="row_upper_width" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Ширина пеналов, мм<br>
        <input id="row_penal_width" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Высота нижнего ряда, мм<br>
        <input id="row_lower_height" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Высота верхнего ряда, мм<br>
        <input id="row_upper_height" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
      <label class="muted">Высота пеналов, мм<br>
        <input id="row_penal_height" type="number" min="1" step="1" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
    </div>
    <p style="margin:10px 0 6px">
      <button class="button" id="reprocess-draft">Обработать сохранённые наблюдения</button>
      <span id="dimensions-status" class="muted"></span>
    </p>
    <div id="dimension-error" class="error hidden"></div>
    <div id="dimension-objects" class="muted"></div>
  </div>

  <div id="result" class="hidden">
    <div class="card">
      <div class="cards" id="kpi"></div>
      <div id="flags"></div>
    </div>
    <div class="card">
      <h3 style="margin:0 0 4px;font-size:15px">Состав</h3>
      <p class="muted" style="margin:0 0 6px">Состав можно править: измените размеры,
        двери или ящики и нажмите «Пересчитать». Excel и КП возьмут исправленный состав.</p>
      <table>
        <thead><tr>
          <th>Модуль</th><th class="num">Ш</th><th class="num">Г</th><th class="num">В</th>
          <th class="num">Корпусов</th><th class="num">Двери</th><th class="num">Ящики</th>
          <th></th>
        </tr></thead>
        <tbody id="modules"></tbody>
      </table>
      <div style="margin-top:10px">
        <button class="button secondary" id="add-module">+ Добавить модуль</button>
        <button class="button" id="recalc" style="background:#1d2330">Пересчитать</button>
        <button class="button" id="approve">Подтвердить состав</button>
        <button class="button secondary" id="to-calculator">Передать в параметрический калькулятор</button>
        <span id="approval-status" class="muted"></span>
      </div>
      <button class="button" id="excel">Скачать Excel</button>
      <button class="button secondary" id="reset">Новый расчёт</button>
      <div id="versions" class="muted" style="margin-top:10px"></div>

      <div style="margin-top:22px;border-top:1px solid #eceff4;padding-top:16px">
        <h3 style="margin:0 0 10px;font-size:15px">Коммерческое предложение</h3>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px">
          <label class="muted">Заказчик<br><input id="kp-client" type="text" placeholder="ФИО или объект" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
          <label class="muted">Скидка, %<br><input id="kp-discount" type="number" min="0" max="30" value="0" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
          <label class="muted">Действует, дней<br><input id="kp-validity" type="number" min="1" max="90" value="14" style="width:100%;padding:7px;border:1px solid #d6dce6;border-radius:7px"></label>
        </div>
        <div style="margin-top:10px" class="muted">
          <label><input type="checkbox" class="kp-variant" value="Стандарт" checked> Стандарт</label>
          <label style="margin-left:14px"><input type="checkbox" class="kp-variant" value="Премиум" checked> Премиум</label>
          <label style="margin-left:14px"><input type="checkbox" class="kp-variant" value="VIP" checked> VIP</label>
        </div>
        <div style="margin-top:8px" class="muted">
          <label><input type="checkbox" id="kp-led"> LED-подсветка</label>
          <label style="margin-left:14px"><input type="checkbox" id="kp-gola"> Профиль GOLA</label>
          <label style="margin-left:14px"><input type="checkbox" id="kp-accessories"> Наполнение (сушка, лоток, поддон)</label>
        </div>
        <div style="margin-top:10px">
          <label class="muted">Картинки мебели для КП (рендеры, фото из проекта)<br>
            <input id="kp-images" type="file" accept="image/*" multiple style="margin-top:6px">
          </label>
          <div id="kp-preview" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px"></div>
        </div>
        <div style="margin-top:8px" class="muted">
          <label><input type="checkbox" id="kp-image"> Добавить эскиз чертежа</label>
        </div>
        <button class="button" id="kp-download" style="margin-top:12px">Скачать КП (Word)</button>
        <button class="button secondary" id="kp-pdf" style="margin-top:12px">Скачать КП (PDF)</button>
      </div>
    </div>
  </div>
</main>
<script>
const nativeFetch = window.fetch.bind(window);
window.fetch = async (input, init = {}) => {
  const headers = new Headers(init.headers || {});
  const token = localStorage.getItem('managerToken');
  if (token) headers.set('X-Manager-Token', token);
  const response = await nativeFetch(input, { ...init, headers });
  if (response.status === 401) {
    const entered = prompt('Введите токен менеджера');
    if (entered) {
      localStorage.setItem('managerToken', entered.trim());
      location.reload();
    }
  }
  return response;
};
const drop = document.getElementById('drop');
const fileInput = document.getElementById('file');
const status = document.getElementById('status');
const statusText = document.getElementById('status-text');
const errorBox = document.getElementById('error');
const result = document.getElementById('result');
const pagesCard = document.getElementById('pages-card');
const pagesBox = document.getElementById('pages');
const pagesHint = document.getElementById('pages-hint');
const pro100Card = document.getElementById('pro100-card');
const pro100Hint = document.getElementById('pro100-hint');
const pro100Summary = document.getElementById('pro100-summary');
const pro100Lines = document.getElementById('pro100-lines');
const pro100Missing = document.getElementById('pro100-missing');
const pro100Actions = document.getElementById('pro100-actions');
let quoteId = null;
let projectId = null;
let currentModules = [];
let draftRunId = null;
let draftMode = false;
let currentSalesRows = [];

const TYPE_OPTIONS = [
  ["lower_base", "Нижняя база"], ["upper_base", "Верхний модуль"], ["penal", "Пенал"],
  ["corner", "Угловой модуль"], ["wardrobe", "Шкаф"], ["open_unit", "Открытая тумба"],
  ["shelf_unit", "Стеллаж"], ["table", "Стол"], ["counter", "Стойка"],
  ["tumbler", "Тумба"], ["column", "Колонна"],
];

function numberCell(index, field, value) {
  return `<td class="num"><input class="cell-input" type="number" min="0"
    data-index="${index}" data-field="${field}" value="${value}"></td>`;
}

function renderModules() {
  document.getElementById('modules').innerHTML = currentModules.map((module, index) => {
    const options = TYPE_OPTIONS.map(([key, label]) =>
      `<option value="${key}"${module.type_key === key ? " selected" : ""}>${label}</option>`
    ).join('');
    return `<tr>
      <td><select class="cell-input" data-index="${index}" data-field="type_key">${options}</select></td>
      ${numberCell(index, 'width', module.width)}
      ${numberCell(index, 'depth', module.depth)}
      ${numberCell(index, 'height', module.height)}
      ${numberCell(index, 'quantity', module.quantity)}
      ${numberCell(index, 'doors', module.doors)}
      ${numberCell(index, 'drawers', module.drawers)}
      <td class="num"><button class="row-remove" data-index="${index}"
        title="Удалить" style="border:0;background:none;cursor:pointer;color:#d64545">✕</button></td>
    </tr>`;
  }).join('');
}

function collectModules() {
  return currentModules.map(module => ({
    type: module.type_key,
    width: Number(module.width) || 0,
    depth: Number(module.depth) || 0,
    height: Number(module.height) || 0,
    quantity: Number(module.quantity) || 1,
    facades: { count: Number(module.doors) || 0 },
    drawers: { count: Number(module.drawers) || 0 },
  }));
}

function rowFromModule(module) {
  const facades = module.facades || {};
  const drawers = module.drawers || {};
  return {
    type: module.type,
    type_key: module.type_key || module.type,
    width: Number(module.width) || 0,
    depth: Number(module.depth) || 0,
    height: Number(module.height) || 0,
    quantity: Number(module.quantity) || 1,
    doors: Number(facades.count) || Number(module.doors) || 0,
    drawers: Number(drawers.count) || Number(module.drawers) || 0,
    shelves: module.sales_explicit_shelves === true && module.shelves !== undefined
      ? Number(module.shelves) : undefined,
    has_glass: !!module.has_glass,
    sales_explicit_shelves: module.sales_explicit_shelves === true,
  };
}

function showDimensionObjects(draft) {
  const box = document.getElementById('dimension-objects');
  const objects = (draft && draft.objects) || [];
  if (!objects.length) {
    box.textContent = 'Наблюдения модели сохранены, но геометрических объектов не обнаружено.';
    return;
  }
  const rows = objects.map(obj => {
    const bbox = obj.bbox_pct || {};
    const children = (obj.children || []).map(c => c.kind).join(', ');
    return `<tr><td>${escapeHtml(obj.id || '')}</td>
      <td>${escapeHtml(obj.type || '')}</td>
      <td>${escapeHtml(obj.zone || '')}</td>
      <td>${bbox.x ?? '—'} / ${bbox.w ?? '—'}%</td>
      <td>${obj.door_count || 0} / ${obj.drawer_count || 0} / ${obj.niche_count || 0} / ${obj.appliance_count || 0}</td>
      <td>${escapeHtml(children)}</td></tr>`;
  }).join('');
  box.innerHTML = `<table><thead><tr><th>Объект</th><th>Кандидат</th><th>Зона</th>
    <th>X / W, %</th><th>Двери / ящики / ниши / техника</th><th>Дочерние элементы</th>
    </tr></thead><tbody>${rows}</tbody></table>
    <p class="muted">Границы корпусов определены по геометрии наблюдений; при вводе
    габарита размеры появятся в миллиметрах. Состав можно править после обработки.</p>`;
}

function showDimensions(data) {
  draftRunId = data.diagnostics_run_id || null;
  const draft = data.unscaled_draft || {};
  document.getElementById('dimensions-card').classList.remove('hidden');
  document.getElementById('dimensions-status').textContent =
    draftRunId ? ('Сохранённая трасса: ' + draftRunId) : 'Трасса не сохранена';
  const error = document.getElementById('dimension-error');
  error.classList.add('hidden');
  error.textContent = '';
  showDimensionObjects(draft);
  status.classList.add('hidden');
  result.classList.add('hidden');
}

function renderDraftResult(data) {
  draftMode = true;
  quoteId = null;
  currentModules = (data.modules || []).map(rowFromModule);
  currentSalesRows = Array.isArray(data.sales_rows)
    ? JSON.parse(JSON.stringify(data.sales_rows)) : [];
  renderModules();
  const dimensions = data.dimensions || {};
  const unresolved = data.unresolved || [];
  document.getElementById('kpi').innerHTML = [
    ['Ширина', (dimensions.width_mm || 0) + ' мм'],
    ['Высота', (dimensions.height_mm || 0) + ' мм'],
    ['Глубина', (dimensions.depth_mm || 0) + ' мм'],
    ['Корпусов', currentModules.length],
    ['Двери', currentModules.reduce((sum, m) => sum + Number(m.doors || 0), 0)],
    ['Ящики', currentModules.reduce((sum, m) => sum + Number(m.drawers || 0), 0)],
  ].map(([label, value]) => `<div class="kpi"><span>${label}</span><b>${value}</b></div>`).join('');
  const flags = [...(data.warnings || []), ...(data.unresolved || []).map(
    item => 'не подтверждено: ' + item
  ), 'Результат пересобран из сохранённых наблюдений — подтвердите состав'];
  document.getElementById('flags').innerHTML = flags.length
    ? flags.map(f => `<div class="flag">⚠ ${escapeHtml(String(f))}</div>`).join('')
    : '';
  document.getElementById('dimensions-card').classList.remove('hidden');
  document.getElementById('dimensions-status').textContent =
    'Готово: ' + currentModules.length + ' объектов. Размеры можно править ниже.';
  document.getElementById('recalc').classList.add('hidden');
  document.getElementById('approve').classList.add('hidden');
  document.getElementById('excel').classList.add('hidden');
  document.getElementById('to-calculator').classList.remove('hidden');
  document.getElementById('result').classList.remove('hidden');
  status.classList.add('hidden');
  pagesCard.classList.add('hidden');
}

function salesType(module) {
  const kind = module.type_key || module.type || 'lower_base';
  if (kind === 'upper_base') return module.has_glass ? 'upper_glass' : 'upper_base';
  if (kind === 'upper_glass') return 'upper_glass';
  if (kind === 'penal' || kind === 'wardrobe' || kind === 'tall_cabinet') return 'penal';
  if (kind === 'open' || kind === 'open_unit' || kind === 'shelf_unit') return 'open';
  if (kind === 'lower_base' || kind === 'corner' || kind === 'tumbler' || kind === 'column') {
    if (Number(module.doors || 0) === 0 && Number(module.drawers || 0) > 0) return 'drawer_base';
    return 'lower_base';
  }
  return 'lower_base';
}

function passToCalculator() {
  let modules;
  if (currentSalesRows.length === currentModules.length) {
    modules = currentModules.map((module, index) => {
      const rich = JSON.parse(JSON.stringify(currentSalesRows[index] || {}));
      const doors = Number(module.doors) || 0;
      const drawers = Number(module.drawers) || 0;
      const row = {
        ...rich,
        type: module.type_key || rich.type || salesType(module),
        width: Number(module.width) || 0,
        height: Number(module.height) || 0,
        depth: Number(module.depth) || 0,
        doors,
        drawers,
        opening: rich.opening || module.opening || 'hinged',
      };
      if (Array.isArray(rich.fronts)) {
        const frontDoors = rich.fronts.filter(f => f.kind === 'hinged' || f.kind === 'lift').length;
        const frontDrawers = rich.fronts.filter(f => f.kind === 'drawer').length;
        if (frontDoors !== doors || frontDrawers !== drawers) {
          delete row.fronts;
        }
      }
      // Полки передаются только как подтверждённые, не подменяем нулём.
      if (row.shelves === undefined || row.shelves === null) delete row.shelves;
      if (module.sales_explicit_shelves === true && module.shelves !== undefined) {
        row.shelves = Number(module.shelves) || 0;
      }
      return row;
    });
  } else {
    modules = currentModules.map(module => {
      const row = {
        type: salesType(module),
        width: Number(module.width) || 0,
        height: Number(module.height) || 0,
        depth: Number(module.depth) || 0,
        doors: Number(module.doors) || 0,
        drawers: Number(module.drawers) || 0,
        opening: module.opening || 'hinged',
      };
      if (module.shelves !== undefined && module.shelves !== '' && module.shelves !== null) {
        row.shelves = Number(module.shelves) || 0;
      }
      return row;
    });
  }
  if (!modules.length) { alert('Сначала получите состав'); return; }
  sessionStorage.setItem('salesDraftModules', JSON.stringify({ modules }));
  window.location = '/sales';
}

drop.addEventListener('click', () => fileInput.click());
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('hover'); });
drop.addEventListener('dragleave', () => drop.classList.remove('hover'));
drop.addEventListener('drop', e => {
  e.preventDefault(); drop.classList.remove('hover');
  if (e.dataTransfer.files.length) upload(e.dataTransfer.files[0]);
});
fileInput.addEventListener('change', () => { if (fileInput.files.length) upload(fileInput.files[0]); });

function money(value) {
  return new Intl.NumberFormat('ru-RU').format(Math.round(value)) + ' ₽';
}

async function upload(file) {
  errorBox.classList.add('hidden');
  result.classList.add('hidden');
  pagesCard.classList.add('hidden');
  pro100Card.classList.add('hidden');
  status.classList.remove('hidden');
  statusText.textContent = 'Загружаю проект…';

  const form = new FormData();
  form.append('file', file);
  try {
    const response = await fetch('/api/projects/import', { method: 'POST', body: form });
    const project = await response.json();
    if (!response.ok) throw new Error(project.detail || 'Не удалось импортировать проект');
    if (!project.ready_for_recognition) {
      status.classList.add('hidden');
      errorBox.textContent = (project.warnings || []).join(' ') ||
        'Проект сохранён, но автоматический разбор этого формата не поддерживается.';
      errorBox.classList.remove('hidden');
      return;
    }
    projectId = project.project_id;
    renderProject(project);
    if (project.pages.length === 1) {
      await analyzePage(projectId, 0);
    } else {
      status.classList.add('hidden');
      pagesCard.classList.remove('hidden');
      if (!project.pages.length && (project.metadata || {}).details_count) {
        runPro100Estimate(projectId);
      }
    }
  } catch (err) {
    status.classList.add('hidden');
    errorBox.textContent = err.message || 'Не удалось связаться с сервером';
    errorBox.classList.remove('hidden');
  }
}

function renderProject(project) {
  const pages = project.pages || [];
  const meta = project.metadata || {};
  const pagesTitle = document.getElementById('pages-title');
  if (pagesTitle) {
    pagesTitle.textContent = pages.length ? 'Страницы проекта' : 'Результат загрузки';
  }
  if (pages.length) {
    pagesHint.textContent = `Найдено страниц: ${pages.length}. Выберите страницу для распознавания.`;
  } else if (meta.details_count) {
    pagesHint.innerHTML =
      `Деталировка ПРО100 загружена: ${meta.details_count} строк, панелей ${meta.panels_count || 0}. ` +
      'Ниже формируется предварительное КП по модели ПРО100.';
  } else {
    pagesHint.textContent = 'Страниц нет: проект содержит только деталировку.';
  }
  pagesBox.innerHTML = pages.map(page => {
    const preview = page.url
      ? `<img src="${page.url}" alt="Страница ${page.index + 1}" loading="lazy">`
      : '<div class="muted" style="height:110px">нет изображения</div>';
    const viewOptions = [
      ['', 'проекция?'], ['plan', 'план'], ['elevation', 'фасад'],
      ['section', 'разрез'], ['render', 'рендер'], ['detail', 'деталь'],
    ].map(([value, label]) =>
      `<option value="${value}"${(page.view_type || '') === value ? ' selected' : ''}>${label}</option>`
    ).join('');
    return `<div class="page-card" data-page="${page.index}">
      <button class="page-button" data-page="${page.index}" ${page.ready ? '' : 'disabled'}>
        ${preview}<span>Страница ${page.index + 1}${page.width_mm ? ` · ${Math.round(page.width_mm)}×${Math.round(page.height_mm)} мм` : ''}</span>
      </button>
      <div class="page-meta">
        <input class="page-room" placeholder="Помещение" value="${escapeHtml(page.room_name || '')}">
        <input class="page-group" placeholder="Группа проекций" value="${escapeHtml(page.view_group || '')}">
        <select class="page-view">${viewOptions}</select>
      </div>
    </div>`;
  }).join('');
  pagesBox.querySelectorAll('.page-button').forEach(button => {
    button.addEventListener('click', () => analyzePage(projectId, Number(button.dataset.page)));
  });
  pagesBox.querySelectorAll('.page-room, .page-group, .page-view').forEach(input => {
    input.addEventListener('change', () => savePageMeta(input.closest('.page-card')));
  });
  if (project.warnings && project.warnings.length) {
    errorBox.innerHTML = project.warnings.map(w => `<div>⚠ ${escapeHtml(w)}</div>`).join('');
    errorBox.classList.remove('hidden');
  }
}

async function runPro100Estimate(id) {
  pro100Card.classList.remove('hidden');
  pro100Hint.textContent = 'Считаю предварительную смету по модели ПРО100…';
  pro100Summary.innerHTML = '';
  pro100Lines.innerHTML = '';
  pro100Missing.innerHTML = '';
  pro100Actions.innerHTML = '';
  try {
    const response = await fetch(`/api/projects/${encodeURIComponent(id)}/pro100-estimate`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Не удалось рассчитать смету по деталировке');
    const financial = data.financial || {};
    const summary = data.summary || {};
    pro100Hint.textContent = data.complete
      ? 'Смета рассчитана по модели ПРО100. Требуется утверждение менеджером.'
      : 'Предварительный расчёт: есть неподтверждённые позиции — требуется проверка технолога и менеджера.';
    pro100Summary.innerHTML = [
      ['Панелей', data.panels || 0],
      ['Строк деталировки', summary.rows ?? '—'],
      ['Наличные', money(financial.final_cash || data.final_cash_diagnostic || 0)],
      ['Безнал', money(financial.final_noncash || data.final_noncash_diagnostic || 0)],
      ['Закупка известно', money(financial.purchase_known || data.purchase_known || 0)],
      ['Неподтверждено', (data.missing || []).length + (data.warnings || []).length],
    ].map(([label, value]) =>
      `<div class="kpi"><span>${escapeHtml(label)}</span><b>${escapeHtml(String(value))}</b></div>`
    ).join('');
    const lines = data.lines || [];
    pro100Lines.innerHTML = lines.length
      ? `<table><thead><tr><th>Позиция</th><th>Роль</th><th class="num">Кол-во</th><th>Ед.</th><th class="num">Цена</th><th class="num">Сумма</th></tr></thead><tbody>${lines.map(line =>
          `<tr><td>${escapeHtml(line.price_name || line.source || '')}</td>` +
          `<td>${escapeHtml(line.role || '')}</td>` +
          `<td class="num">${escapeHtml(String(line.quantity ?? ''))}</td>` +
          `<td>${escapeHtml(String(line.unit || ''))}</td>` +
          `<td class="num">${money(line.unit_price || 0)}</td>` +
          `<td class="num">${money(line.amount || 0)}</td></tr>`
        ).join('')}</tbody></table>`
      : '<p class="muted">Строки сметы не сформированы.</p>';
    const missing = [
      ...(data.warnings || []),
      ...((data.missing || []).map(item => {
        if (typeof item === 'string') return item;
        return item.source || item.reason || JSON.stringify(item);
      })),
    ];
    pro100Missing.innerHTML = missing.length
      ? `<b>Что требует подтверждения:</b><ul style="margin:6px 0 0;padding-left:18px">${missing.slice(0, 20).map(item =>
          `<li>${escapeHtml(String(item))}</li>`).join('')}</ul>` +
        (missing.length > 20 ? `<div>…и ещё ${missing.length - 20}</div>` : '')
      : '';
    pro100Actions.innerHTML =
      `<a class="button" target="_blank" href="/api/projects/${encodeURIComponent(id)}/pro100-kp">Открыть предварительное КП →</a>`;
  } catch (err) {
    pro100Hint.textContent = 'Не удалось рассчитать предварительное КП: ' + (err.message || String(err));
  }
}

async function savePageMeta(card) {
  if (!card) return;
  const pageIndex = Number(card.dataset.page);
  const payload = {
    room_name: card.querySelector('.page-room').value,
    view_group: card.querySelector('.page-group').value,
    view_type: card.querySelector('.page-view').value,
  };
  try {
    const response = await fetch(`/api/projects/${projectId}/pages/${pageIndex}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const data = await response.json();
      alert(data.detail || 'Не удалось сохранить проекцию');
    }
  } catch (err) {
    alert('Не удалось сохранить проекцию');
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

async function analyzePage(id, pageIndex) {
  errorBox.classList.add('hidden');
  result.classList.add('hidden');
  status.classList.remove('hidden');
  statusText.textContent = `Распознаю страницу ${pageIndex + 1} — это занимает до минуты…`;
  try {
    const response = await fetch(`/api/projects/${id}/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ page_index: pageIndex }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Ошибка распознавания');
    if (!data.ok) {
      if (data.recognition_status === 'needs_dimensions' && data.unscaled_draft) {
        showDimensions(data);
        return;
      }
      status.classList.add('hidden');
      const questions = (data.questions || []).join('; ');
      errorBox.textContent = 'Не удалось получить состав: ' +
        (data.reason || 'модули не найдены') + (questions ? '. ' + questions : '');
      errorBox.classList.remove('hidden');
      return;
    }
    pagesCard.classList.add('hidden');
    render(data);
  } catch (err) {
    status.classList.add('hidden');
    errorBox.textContent = err.message || 'Не удалось связаться с сервером';
    errorBox.classList.remove('hidden');
  }
}

function render(data) {
  draftMode = false;
  quoteId = data.quote_id;
  const totals = data.totals;
  document.getElementById('kpi').innerHTML = [
    ['Габарит', (data.total_width_mm || 0) + ' мм'],
    ['Двери', data.doors],
    ['Ящики', data.drawers],
    ['Себестоимость', money(totals.cost_price)],
    ['Клиенту (наличные)', money(totals.final_cash)],
    ['Клиенту (безнал)', money(totals.final_noncash)],
  ].map(([label, value]) => `<div class="kpi"><span>${label}</span><b>${value}</b></div>`).join('');

  const flags = [...(data.flags || []), ...((data.validation || {}).questions || [])];
  if ((data.missing_prices || []).length) {
    flags.push('без цены в прайсе: ' + data.missing_prices.join(', '));
  }
  if (data.can_issue_kp === false) {
    flags.push('КП блокируется — есть позиции без цены, нужен счёт поставщика');
  }
  if (data.needs_manager_review) {
    flags.push('Требуется проверка и корректировка состава менеджером');
  }
  document.getElementById('flags').innerHTML = flags.length
    ? flags.map(f => `<div class="flag">⚠ ${escapeHtml(String(f))}</div>`).join('')
    : '';

  currentModules = (data.modules || []).map(m => ({ ...m }));
  currentSalesRows = Array.isArray(data.sales_rows)
    ? JSON.parse(JSON.stringify(data.sales_rows)) : [];
  renderModules();
  document.getElementById('recalc').classList.remove('hidden');
  document.getElementById('approve').classList.remove('hidden');
  document.getElementById('excel').classList.remove('hidden');
  document.getElementById('to-calculator').classList.remove('hidden');
  loadVersions();

  status.classList.add('hidden');
  pagesCard.classList.add('hidden');
  result.classList.remove('hidden');
}

async function loadVersions() {
  if (!quoteId) return;
  const box = document.getElementById('versions');
  try {
    const response = await fetch(`/api/quotes/${quoteId}/versions`);
    if (!response.ok) return;
    const data = await response.json();
    const versions = data.versions || [];
    box.textContent = versions.length
      ? 'История: ' + versions.map(v => `v${v.version_no} (${v.reason})`).join(', ')
      : '';
  } catch (err) {
    box.textContent = '';
  }
}

// Изменение ячейки таблицы
document.getElementById('modules').addEventListener('input', (event) => {
  const target = event.target;
  if (!target.dataset || target.dataset.index === undefined) return;
  const index = Number(target.dataset.index);
  const field = target.dataset.field;
  if (!currentModules[index]) return;
  currentModules[index][field] = target.value;
});

// Удаление строки
document.getElementById('modules').addEventListener('click', (event) => {
  if (!event.target.classList.contains('row-remove')) return;
  const index = Number(event.target.dataset.index);
  currentModules.splice(index, 1);
  renderModules();
});

document.getElementById('add-module').addEventListener('click', () => {
  currentModules.push({
    type_key: 'lower_base', type: 'Нижняя база',
    width: 600, depth: 560, height: 850, quantity: 1, doors: 1, drawers: 0,
  });
  renderModules();
});

document.getElementById('recalc').addEventListener('click', async () => {
  if (!quoteId) return;
  const button = document.getElementById('recalc');
  button.disabled = true;
  button.textContent = 'Считаю…';
  try {
    const response = await fetch('/api/recalc/' + quoteId, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ modules: collectModules() }),
    });
    const data = await response.json();
    if (!response.ok) {
      alert(data.detail || 'Не удалось пересчитать');
      return;
    }
    currentModules = data.modules.map(m => ({ ...m }));
    renderModules();
    const totals = data.totals;
    document.getElementById('kpi').innerHTML = [
      ['Габарит', (data.total_width_mm || 0) + ' мм'],
      ['Двери', data.doors],
      ['Ящики', data.drawers],
      ['Себестоимость', money(totals.cost_price)],
      ['Клиенту (наличные)', money(totals.final_cash)],
      ['Клиенту (безнал)', money(totals.final_noncash)],
    ].map(([label, value]) => `<div class="kpi"><span>${label}</span><b>${value}</b></div>`).join('');
    const flags = [...(data.missing_prices || []).map(p => 'без цены в прайсе: ' + p)];
    document.getElementById('flags').innerHTML = flags.length
      ? flags.map(f => `<div class="flag">⚠ ${escapeHtml(String(f))}</div>`).join('') : '';
    loadVersions();
    document.getElementById('approval-status').textContent = 'не подтверждено';
  } finally {
    button.disabled = false;
    button.textContent = 'Пересчитать';
  }
});

document.getElementById('approve').addEventListener('click', async () => {
  if (!quoteId) return;
  const button = document.getElementById('approve');
  button.disabled = true;
  try {
    const response = await fetch('/api/quotes/' + quoteId + '/approve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approved_by: 'manager' }),
    });
    if (!response.ok) { alert('Не удалось подтвердить состав'); return; }
    const data = await response.json();
    document.getElementById('approval-status').textContent =
      'подтверждено: ' + (data.approval.approved_by || 'manager');
  } finally {
    button.disabled = false;
  }
});

document.getElementById('excel').addEventListener('click', () => {
  if (quoteId) window.location = '/api/excel/' + quoteId;
});
document.getElementById('kp-images').addEventListener('change', (event) => {
  const box = document.getElementById('kp-preview');
  box.innerHTML = '';
  for (const file of event.target.files) {
    const img = document.createElement('img');
    img.src = URL.createObjectURL(file);
    img.style.cssText = 'width:96px;height:72px;object-fit:cover;border-radius:8px;border:1px solid #d6dce6';
    box.appendChild(img);
  }
});

async function downloadKp(endpoint, filename) {
  if (!quoteId) return;
  const variants = [...document.querySelectorAll('.kp-variant:checked')].map(el => el.value);
  if (!variants.length) { alert('Выберите хотя бы один вариант'); return; }
  const payload = {
    variants,
    client: document.getElementById('kp-client').value,
    discount: Number(document.getElementById('kp-discount').value || 0),
    validity_days: Number(document.getElementById('kp-validity').value || 14),
    led: document.getElementById('kp-led').checked,
    gola: document.getElementById('kp-gola').checked,
    accessories: document.getElementById('kp-accessories').checked,
    image: document.getElementById('kp-image').checked,
  };
  const form = new FormData();
  form.append('payload', JSON.stringify(payload));
  const files = document.getElementById('kp-images').files;
  for (const file of files) form.append('images', file);
  const response = await fetch(endpoint + quoteId, { method: 'POST', body: form });
  if (!response.ok) { alert('Не удалось собрать КП: ' + response.status); return; }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

document.getElementById('kp-download').addEventListener('click', () =>
  downloadKp('/api/kp/', 'Коммерческое предложение.docx'));
document.getElementById('kp-pdf').addEventListener('click', () =>
  downloadKp('/api/kp-pdf/', 'Коммерческое предложение.pdf'));
document.getElementById('reset').addEventListener('click', () => {
  result.classList.add('hidden');
  pagesCard.classList.add('hidden');
  document.getElementById('dimensions-card').classList.add('hidden');
  errorBox.classList.add('hidden');
  fileInput.value = '';
  quoteId = null;
  projectId = null;
  draftRunId = null;
  draftMode = false;
  currentModules = [];
  currentSalesRows = [];
});
document.getElementById('reprocess-draft').addEventListener('click', async () => {
  const error = document.getElementById('dimension-error');
  const statusBox = document.getElementById('dimensions-status');
  error.classList.add('hidden');
  error.textContent = '';
  if (!draftRunId) { error.textContent = 'Нет сохранённой трассы для повторной обработки'; error.classList.remove('hidden'); return; }
  const val = id => {
    const raw = document.getElementById(id).value;
    return raw === '' ? undefined : Number(raw);
  };
  const payload = {
    width_mm: val('dim_width'), height_mm: val('dim_height'), depth_mm: val('dim_depth'),
    lower_width_mm: val('row_lower_width'), upper_width_mm: val('row_upper_width'),
    penal_width_mm: val('row_penal_width'),
    lower_height_mm: val('row_lower_height'), upper_height_mm: val('row_upper_height'),
    penal_height_mm: val('row_penal_height'),
  };
  const anyRowWidth = payload.lower_width_mm > 0 || payload.upper_width_mm > 0 || payload.penal_width_mm > 0;
  const anyRowHeight = payload.lower_height_mm > 0 || payload.upper_height_mm > 0 || payload.penal_height_mm > 0;
  if (!(payload.depth_mm > 0) || !(payload.width_mm > 0 || anyRowWidth) || !(payload.height_mm > 0 || anyRowHeight)) {
    error.textContent = 'Укажите глубину и общую ширину/высоту (или привязки рядов)';
    error.classList.remove('hidden');
    return;
  }
  const button = document.getElementById('reprocess-draft');
  button.disabled = true;
  statusBox.textContent = 'Пересобираю сохранённые наблюдения…';
  try {
    const response = await fetch('/api/recognition-diagnostics/runs/' + encodeURIComponent(draftRunId) + '/reprocess', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Не удалось пересобрать наблюдения');
    showDimensionObjects({ objects: data.objects || [] });
    renderDraftResult(data);
  } catch (err) {
    error.textContent = err.message || String(err);
    error.classList.remove('hidden');
    statusBox.textContent = '';
  } finally {
    button.disabled = false;
  }
});
document.getElementById('to-calculator').addEventListener('click', passToCalculator);
</script>
</body>
</html>
"""



# ── Заказ из нескольких изделий в основной Web-панели ─────────────────
def _order_products(payload: dict[str, Any]) -> list[OrderProduct]:
    products = []
    for index, p in enumerate(payload.get("products") or [], start=1):
        products.append(OrderProduct(
            id=str(p.get("id") or f"P{index:02d}"),
            name=str(p.get("name") or f"Изделие {index}"),
            room=str(p.get("room") or ""),
            material_cost=float(p.get("material") or 0),
            edge_cost=float(p.get("edge") or 0),
            facade_cost=float(p.get("facade") or 0),
            hardware_cost=float(p.get("hardware") or 0),
            countertop_cost=float(p.get("countertop") or 0),
        ))
    return products


def _calculate_web_order(payload: dict[str, Any]):
    products = _order_products(payload)
    return calculate_order(
        products,
        trips=int(payload.get("trips") or 1),
        pickup=bool(payload.get("pickup")),
        delivery_override=payload.get("delivery_override"),
        measurement_fee=float(payload.get("measurement") or 2500),
        policy=load_default_policy_sync(),
    )


@app.get("/order", response_class=HTMLResponse)
def order_page() -> str:
    return ORDER_HTML


def _require_owner(request: Request, stored: dict) -> None:
    """Доступ к заказу — только его владельцу (identity из сессии/токена)."""
    if str(stored.get("owner") or "local") != require_manager(request).id:
        raise HTTPException(403, "Нет доступа к заказу")


@app.get("/api/orders")
def orders_list(request: Request) -> dict:
    return {"orders": list_orders(require_manager(request).id)}


@app.get("/api/orders/{order_id}")
def order_get(order_id: str, request: Request) -> dict:
    stored = load_order(order_id)
    if not stored:
        raise HTTPException(404, "Заказ не найден")
    _require_owner(request, stored)
    calc = _calculate_web_order(stored.get("meta", {}).get("payload", {"products": stored["products"]}))
    return {"stored": stored, "totals": calc.as_dict(), "versions": list_versions(order_id)}


@app.post("/api/orders/{order_id}")
def order_save(order_id: str, payload: dict, request: Request) -> dict:
    if not payload.get("products"):
        raise HTTPException(400, "В заказе нет изделий")
    manager = require_manager(request)
    stored = load_order(order_id)
    if stored is not None:
        _require_owner(request, stored)
    calc = _calculate_web_order(payload)
    expected = payload.get("expected_version")
    try:
        saved = save_order(
            order_id, payload.get("products", []), totals=calc.as_dict(),
            price_version=str(payload.get("price_version") or "current"),
            policy_version=str(getattr(settings, "policy_version", "1.0") or "1.0"),
            reason=str(payload.get("reason") or "web-order"),
            meta={"payload": payload, "customer": payload.get("customer", {}),
                  "property": payload.get("property", {}), "rooms": payload.get("rooms", [])},
            owner=manager.id,
            expected_version=int(expected) if expected is not None else None,
            require_owner=manager.id,
        )
    except OrderOwnershipError:
        raise HTTPException(403, "Нет доступа к заказу") from None
    except MissingExpectedVersionError:
        return JSONResponse(
            {"detail": "Для изменения заказа нужен expected_version"},
            status_code=428,
        )
    except OrderConflictError as exc:
        return JSONResponse(
            {
                "detail": str(exc),
                "current_version": exc.current,
                "expected_version": exc.expected,
            },
            status_code=409,
        )
    return {"saved": saved, "totals": calc.as_dict()}


@app.get("/api/orders/{order_id}/versions")
def order_versions(order_id: str, request: Request) -> dict:
    stored = load_order(order_id)
    if not stored:
        raise HTTPException(404, "Заказ не найден")
    _require_owner(request, stored)
    return {"versions": list_versions(order_id)}


@app.post("/api/orders/{order_id}/approve")
def order_approve(order_id: str, request: Request, payload: dict) -> dict:
    stored = load_order(order_id)
    if not stored:
        raise HTTPException(404, "Заказ не найден")
    _require_owner(request, stored)
    manager = require_manager(request)
    if payload.get("version") is None:
        return JSONResponse(
            {"detail": "Укажите сохранённую version для утверждения"},
            status_code=400,
        )
    version_no = int(payload["version"])
    version_snapshot = load_version(order_id, version_no)
    if version_snapshot is None:
        raise HTTPException(404, "Версия заказа не найдена")
    totals = version_snapshot.get("totals") or {}
    calc = order_totals_from_snapshot(totals)
    if not calc.can_issue_kp:
        return JSONResponse(
            {"detail": "КП заблокировано", "reasons": calc.blocking_reasons},
            status_code=409,
        )
    if not order_is_balanced(calc):
        return JSONResponse(
            {"detail": "Сумма строк КП не равна итогу"},
            status_code=409,
        )
    snapshot = {
        "order_id": order_id,
        "version_no": version_no,
        "totals": calc.as_dict(),
        "kp": kp_markdown(calc),
        "price_version": version_snapshot.get("price_version"),
        "policy_version": version_snapshot.get("policy_version"),
        "approved_by": manager.id,
    }
    return {"approval": approve_order(order_id, version_no, snapshot, manager.id)}


@app.get("/api/orders/{order_id}/approval")
def order_approval(order_id: str, request: Request) -> dict:
    stored = load_order(order_id)
    if not stored:
        raise HTTPException(404, "Заказ не найден")
    _require_owner(request, stored)
    return {"approval": get_approval(order_id)}


@app.get("/api/orders/{order_id}/kp")
def order_kp(order_id: str, request: Request) -> dict:
    stored = load_order(order_id)
    if not stored:
        raise HTTPException(404, "Заказ не найден")
    _require_owner(request, stored)
    approval = get_approval(order_id)
    if approval:
        return {"markdown": approval.get("kp", ""), "frozen": True,
                "version": approval.get("version_no")}
    calc = _calculate_web_order(stored["meta"]["payload"])
    if not calc.can_issue_kp:
        return JSONResponse(
            {"detail": "КП заблокировано", "reasons": calc.blocking_reasons},
            status_code=409,
        )
    if not order_is_balanced(calc):
        return JSONResponse(
            {"detail": "Сумма строк КП не равна итогу"},
            status_code=409,
        )
    return {"markdown": kp_markdown(calc), "frozen": False}


@app.get("/api/orders/{order_id}/excel")
def order_excel(order_id: str, request: Request):
    stored = load_order(order_id)
    if not stored:
        raise HTTPException(404, "Заказ не найден")
    _require_owner(request, stored)
    approval = get_approval(order_id)
    if approval and approval.get("totals"):
        calc = order_totals_from_snapshot(approval["totals"])
    else:
        calc = _calculate_web_order(stored["meta"]["payload"])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = write_excel(calc, OUT_DIR / f"order_{order_id}.xlsx")
    return FileResponse(path, filename=f"order_{order_id}.xlsx")


ORDER_HTML = """<!doctype html><html lang=ru><meta charset=utf-8>
<title>Заказ — ПРО МЕБЕЛЬ</title>
<style>body{font-family:Arial;margin:24px;max-width:1100px}input{width:100px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:5px}button{margin:3px}</style>
<h2>Заказ из нескольких изделий</h2>
<p><input id=oid placeholder="ID заказа" style="width:180px"> <input id=customer placeholder="Клиент"> <input id=property placeholder="Объект">
<button onclick=save()>Сохранить заказ</button> <button onclick=loadOrders()>Мои заказы</button></p>
<table><thead><tr><th>Название</th><th>Помещение</th><th>Материалы</th><th>Кромка</th><th>Фасад</th><th>Фурнитура</th><th>Столешница</th><th></th></tr></thead><tbody id=rows></tbody></table>
<p><button onclick=add()>Добавить изделие</button>
Рейсы <input id=trips type=number value=1> <label><input id=pickup type=checkbox> самовывоз</label>
Доставка override <input id=delivery type=number></p>
<pre id=out></pre><script>
let P=[];
function draw(){const b=document.querySelector('#rows');b.innerHTML='';P.forEach((p,i)=>{let tr=document.createElement('tr');
tr.innerHTML=`<td><input id=n${i} value="${p.name||''}"></td><td><input id=r${i} value="${p.room||''}"></td>
<td><input id=m${i} type=number value="${p.material||0}"></td><td><input id=e${i} type=number value="${p.edge||0}"></td>
<td><input id=f${i} type=number value="${p.facade||0}"></td><td><input id=h${i} type=number value="${p.hardware||0}"></td>
<td><input id=c${i} type=number value="${p.countertop||0}"></td><td><button onclick="del(${i})">×</button></td>`;b.appendChild(tr)})}
function add(){P.push({name:'Тумба',room:'Кухня',material:0,edge:0,facade:0,hardware:0,countertop:0});draw()}
function del(i){P.splice(i,1);draw()}
function read(){P.forEach((p,i)=>{p.name=document.querySelector('#n'+i).value;p.room=document.querySelector('#r'+i).value;
for(const [k,x] of [['material','m'],['edge','e'],['facade','f'],['hardware','h'],['countertop','c']])p[k]=Number(document.querySelector('#'+x+i).value||0)});
return {products:P,customer:document.querySelector('#customer').value,property:document.querySelector('#property').value,
trips:Number(document.querySelector('#trips').value||1),pickup:document.querySelector('#pickup').checked,
delivery_override:document.querySelector('#delivery').value?Number(document.querySelector('#delivery').value):null}}
async function save(){const id=document.querySelector('#oid').value||('order-'+Date.now());const r=await fetch('/api/orders/'+id,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(read())});document.querySelector('#out').textContent=JSON.stringify(await r.json(),null,2)}
async function loadOrders(){const r=await fetch('/api/orders');document.querySelector('#out').textContent=JSON.stringify(await r.json(),null,2)}
add();draw();
</script></html>"""
