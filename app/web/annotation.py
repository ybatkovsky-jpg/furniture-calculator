"""Интерактивная bbox-разметка реальных чертежей в Web."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.services.recognition_annotation import (
    ROOT,
    annotate_metadata,
    export_disputed,
    load_annotation,
    load_tasks,
    save_annotation,
    task_by_id,
)
from app.web.auth import require_manager

router = APIRouter()


@router.get("/annotation", response_class=HTMLResponse)
async def annotation_page() -> HTMLResponse:
    return HTMLResponse(ANNOTATION_HTML)


@router.get("/api/annotation/tasks")
async def annotation_tasks() -> JSONResponse:
    tasks = []
    for task in load_tasks():
        tasks.append({
            **task,
            "image_url": f"/api/annotation/image/{task['id']}",
            **annotate_metadata(task["id"]),
        })
    return JSONResponse({"tasks": tasks})


@router.get("/api/annotation/image/{task_id}")
async def annotation_image(task_id: str) -> FileResponse:
    task = task_by_id(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="задача не найдена")
    image_path = str(task.get("image") or "").replace("\\", "/")
    path = (ROOT / image_path).resolve()
    if ROOT not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="изображение не найдено")
    return FileResponse(path)


@router.get("/api/annotation/items/{task_id}")
async def annotation_item(task_id: str) -> JSONResponse:
    task = task_by_id(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="задача не найдена")
    annotation = load_annotation(task_id)
    if annotation is None:
        annotation = {
            "task_id": task_id,
            "image": task.get("image"),
            "split": task.get("split"),
            "scope": task.get("scope"),
            "classes": task.get("classes"),
            "labels": [],
            "annotator": "",
            "updated_at": "",
        }
    return JSONResponse(annotation)


@router.post("/api/annotation/items/{task_id}")
async def annotation_save(
    task_id: str,
    request: Request,
    payload: dict[str, Any] = Body(default={}),  # noqa: B008
) -> JSONResponse:
    manager = require_manager(request)
    try:
        annotation = save_annotation(
            task_id, payload, annotator=manager.id
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(annotation)


@router.post("/api/annotation/disputed/export")
async def annotation_export(request: Request) -> JSONResponse:
    require_manager(request)
    payload = export_disputed()
    return JSONResponse({
        "items": len(payload["items"]),
        "note": payload["note"],
    })


ANNOTATION_HTML = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ПРО МЕБЕЛЬ — разметка чертежей</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; font-family: "Segoe UI", Arial, sans-serif; color: #172033;
       background: #eef2f7; }
header { display: flex; gap: 18px; align-items: baseline; padding: 14px 22px;
         background: #172033; color: #fff; }
header h1 { margin: 0; font-size: 19px; font-weight: 600; }
header span { color: #aab7cc; font-size: 13px; }
main { display: grid; grid-template-columns: 290px 1fr; min-height: calc(100vh - 52px); }
aside { padding: 14px; border-right: 1px solid #cfd6e2; background: #fff; }
aside h2 { font-size: 14px; margin: 0 0 10px; }
.task { display: block; width: 100%; text-align: left; padding: 8px 10px;
        margin-bottom: 6px; border: 1px solid #d8deea; background: #fff;
        border-radius: 7px; cursor: pointer; font-size: 13px; }
.task:hover, .task.active { border-color: #2f6fed; background: #eef4ff; }
.badge { display: inline-block; font-size: 10px; padding: 1px 6px; border-radius: 9px;
         margin-left: 5px; background: #e6ebf4; color: #40516e; }
.badge.train { background: #e8f5ec; color: #256b3a; }
.badge.val { background: #fff5df; color: #85610d; }
.badge.test { background: #fde8e8; color: #9b2b2b; }
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
           padding: 10px 16px; background: #fff; border-bottom: 1px solid #cfd6e2; }
.toolbar label { font-size: 13px; }
select, button, input[type=text] { font: inherit; border: 1px solid #c7d0df;
        border-radius: 6px; padding: 6px 9px; background: #fff; }
button { cursor: pointer; }
button.primary { background: #2f6fed; color: #fff; border-color: #2f6fed; }
button.danger { color: #b42318; }
.view { display: grid; grid-template-columns: 1fr 280px; min-height: calc(100vh - 110px); }
#wrap { overflow: auto; padding: 14px; background: #dfe5ef; }
#stage { position: relative; display: inline-block; line-height: 0;
         transform-origin: top left; box-shadow: 0 4px 18px rgba(20,35,70,.25); }
#page { display: block; user-select: none; max-width: none; }
#drawLayer { position: absolute; inset: 0; cursor: crosshair; }
.box { position: absolute; border: 2px solid #2f6fed; background: rgba(47,111,237,.08);
       line-height: 1.1; cursor: pointer; }
.box.selected { outline: 3px solid #f79009; outline-offset: 1px; z-index: 5; }
.box.disputed { border-style: dashed; border-color: #b42318; }
.box .tag { position: absolute; left: -2px; top: -20px; font-size: 11px;
            background: #2f6fed; color: #fff; padding: 2px 5px; border-radius: 4px;
            white-space: nowrap; }
.box.disputed .tag { background: #b42318; }
.newbox { position: absolute; border: 2px dashed #f79009; background: rgba(247,144,9,.14); }
.side { padding: 14px; background: #fff; border-left: 1px solid #cfd6e2; }
.side h2 { font-size: 14px; margin: 0 0 8px; }
.hint { font-size: 12px; color: #5e6b82; line-height: 1.45; }
.side label { display: block; font-size: 12px; color: #48556b; margin: 12px 0 4px; }
.side input[type=text], .side textarea { width: 100%; font: inherit; }
.side textarea { min-height: 75px; border: 1px solid #c7d0df; border-radius: 6px; padding: 6px; }
#status { padding: 8px 16px; background: #f8fafc; color: #526078; font-size: 13px;
          border-top: 1px solid #cfd6e2; }
.row { display: flex; gap: 6px; margin-top: 12px; }
.list { max-height: 220px; overflow: auto; margin-top: 12px; border-top: 1px solid #e4e9f2;
        padding-top: 8px; }
.item { display: flex; justify-content: space-between; gap: 8px; font-size: 12px;
        padding: 4px 2px; cursor: pointer; border-bottom: 1px solid #f0f3f8; }
.item:hover { background: #f4f8ff; }
.item.disputed { color: #b42318; }
.hidden { display: none; }
</style>
</head>
<body>
<header>
  <h1>ПРО МЕБЕЛЬ — bbox-разметка реальных чертежей</h1>
  <span>Спорные элементы помечаются и выгружаются технологу отдельно</span>
</header>
<main>
  <aside>
    <h2>Листы</h2>
    <div id="tasks" class="hint">Загрузка…</div>
  </aside>
  <section>
    <div class="toolbar">
      <label>Класс
        <select id="cls">
          <option value="module">Корпус</option>
          <option value="door">Дверь</option>
          <option value="drawer">Ящик</option>
          <option value="shelf">Полка</option>
          <option value="niche">Ниша</option>
          <option value="equipment">Техника</option>
          <option value="decor">Декор</option>
        </select>
      </label>
      <button id="zoomOut">−</button><button id="zoomIn">+</button>
      <button id="save" class="primary">Сохранить разметку</button>
      <button id="exportDisputed">Выгрузить спорные</button>
      <button id="recognizeView">Распознать выбранную проекцию</button>
      <span id="splitBadge" class="badge"></span>
    </div>
    <div class="view">
      <div id="wrap"><div id="stage">
        <img id="page" alt="чертёж">
        <div id="drawLayer"></div>
        <div id="boxes"></div>
      </div></div>
      <div class="side">
        <h2>Выбранный бокс</h2>
        <div class="hint">Потяните мышью по изображению, чтобы создать бокс. Нажмите на бокс, чтобы выбрать его; удалите или отметьте спорным.</div>
        <div class="hint" id="selectedInfo">Бокс не выбран</div>
        <label>Комментарий технологу</label>
        <textarea id="comment" placeholder="Что именно вызывает сомнение"></textarea>
        <label><input type="checkbox" id="disputed"> Спорный элемент</label>
        <div class="row">
          <button id="delete" class="danger">Удалить бокс</button>
        </div>
        <div class="list" id="list"></div>
      </div>
    </div>
    <div id="status">Выберите лист слева.</div>
  </section>
</main>
<script>
let tasks = [];
let currentTask = null;
let labels = [];
let selected = -1;
let scale = 0.45;
let natural = {width: 1, height: 1};
const colors = {module:'#2f6fed',door:'#0f8a6b',drawer:'#7c4dff',shelf:'#ad6800',niche:'#0b7285',equipment:'#b42318',decor:'#6c5ce7'};
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `HTTP ${response.status}`);
  }
  return response.json();
}
function renderTasks() {
  $('tasks').innerHTML = tasks.map(t => `
    <button class="task ${currentTask?.id === t.id ? 'active' : ''}" data-id="${esc(t.id)}">
      ${esc(t.title)}<br>
      <span class="badge ${esc(t.split)}">${esc(t.split)}</span>
      <span class="badge">${t.annotated ? `${t.labels} бокс.` : 'не размечен'}</span>
    </button>`).join('');
  document.querySelectorAll('.task').forEach(button => {
    button.onclick = () => loadTask(button.dataset.id);
  });
}
async function loadTask(taskId) {
  currentTask = tasks.find(t => t.id === taskId);
  if (!currentTask) return;
  const record = await api(`/api/annotation/items/${taskId}`);
  labels = record.labels || [];
  selected = -1;
  $('splitBadge').textContent = currentTask.split;
  $('splitBadge').className = `badge ${currentTask.split}`;
  $('status').textContent = `Лист ${taskId}, классов: ${labels.length}`;
  $('comment').value = '';
  $('disputed').checked = false;
  const image = $('page');
  image.onload = () => {
    natural = {width: image.naturalWidth, height: image.naturalHeight};
    draw();
  };
  image.src = `${currentTask.image_url}?t=${Date.now()}`;
  renderTasks();
}
function draw() {
  const stage = $('stage');
  stage.style.transform = `scale(${scale})`;
  $('boxes').innerHTML = labels.map((item, index) => {
    const [x, y, w, h] = item.bbox;
    const left = x / natural.width * 100;
    const top = y / natural.height * 100;
    const width = w / natural.width * 100;
    const height = h / natural.height * 100;
    return `<div class="box ${index === selected ? 'selected' : ''} ${item.disputed ? 'disputed' : ''}"
      data-index="${index}" style="left:${left}%;top:${top}%;width:${width}%;height:${height}%;border-color:${colors[item.class] || '#2f6fed'}">
      <span class="tag">${esc(item.class)}${item.disputed ? ' • спорный' : ''}</span></div>`;
  }).join('');
  document.querySelectorAll('.box').forEach(box => {
    box.onpointerdown = (event) => {
      event.stopPropagation();
      selected = Number(box.dataset.index);
      syncSelected();
      draw();
    };
  });
  $('list').innerHTML = labels.map((item, index) => `
    <div class="item ${item.disputed ? 'disputed' : ''}" data-index="${index}">
      <span>${index + 1}. ${esc(item.class)}${item.disputed ? ' — спорный' : ''}</span>
      <span>${Math.round(item.bbox[0])},${Math.round(item.bbox[1])}</span>
    </div>`).join('');
  document.querySelectorAll('.item').forEach(row => {
    row.onclick = () => { selected = Number(row.dataset.index); syncSelected(); draw(); };
  });
}
function syncSelected() {
  const item = labels[selected];
  $('selectedInfo').textContent = item
    ? `Бокс ${selected + 1}: ${item.class}, [${item.bbox.map(v => Math.round(v)).join(', ')}]`
    : 'Бокс не выбран';
  $('comment').value = item?.comment || '';
  $('disputed').checked = Boolean(item?.disputed);
}
function pin(event) {
  const rect = $('page').getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(natural.width, (event.clientX - rect.left) / rect.width * natural.width)),
    y: Math.max(0, Math.min(natural.height, (event.clientY - rect.top) / rect.height * natural.height)),
  };
}
let dragging = null;
$('drawLayer').onpointerdown = (event) => {
  if (!currentTask) return;
  const start = pin(event);
  dragging = {start, element: document.createElement('div')};
  dragging.element.className = 'newbox';
  $('boxes').appendChild(dragging.element);
  $('drawLayer').setPointerCapture(event.pointerId);
};
$('drawLayer').onpointermove = (event) => {
  if (!dragging) return;
  const point = pin(event);
  const x = Math.min(dragging.start.x, point.x);
  const y = Math.min(dragging.start.y, point.y);
  const w = Math.abs(point.x - dragging.start.x);
  const h = Math.abs(point.y - dragging.start.y);
  Object.assign(dragging.element.style, {
    left: `${x / natural.width * 100}%`, top: `${y / natural.height * 100}%`,
    width: `${w / natural.width * 100}%`, height: `${h / natural.height * 100}%`,
  });
  dragging.current = {x, y, w, h};
};
$('drawLayer').onpointerup = (event) => {
  if (!dragging) return;
  const current = dragging.current;
  if (dragging.element) dragging.element.remove();
  dragging = null;
  if (!current || current.w < 4 || current.h < 4) return;
  labels.push({class: $('cls').value, bbox: [current.x, current.y, current.w, current.h], disputed: false, comment: '', source: 'web_annotation'});
  selected = labels.length - 1;
  syncSelected();
  draw();
};
$('comment').oninput = () => {
  if (labels[selected]) labels[selected].comment = $('comment').value;
};
$('disputed').onchange = () => {
  if (labels[selected]) { labels[selected].disputed = $('disputed').checked; draw(); }
};
$('delete').onclick = () => {
  if (selected < 0) return;
  labels.splice(selected, 1);
  selected = -1;
  syncSelected();
  draw();
};
$('zoomIn').onclick = () => { scale = Math.min(2.5, scale * 1.2); draw(); };
$('zoomOut').onclick = () => { scale = Math.max(0.2, scale / 1.2); draw(); };
$('save').onclick = async () => {
  if (!currentTask) return;
  try {
    const record = await api(`/api/annotation/items/${currentTask.id}`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({labels, image_size: [natural.width, natural.height]}),
    });
    labels = record.labels || [];
    currentTask.annotated = true;
    currentTask.labels = labels.length;
    $('status').textContent = `Сохранено: ${labels.length} боксов, ${new Date().toLocaleTimeString()}`;
    renderTasks();
    draw();
  } catch (error) { $('status').textContent = `Ошибка: ${error.message}`; }
};
$('exportDisputed').onclick = async () => {
  try {
    const response = await fetch('/api/annotation/disputed/export', {method: 'POST'});
    const data = await response.json();
    $('status').textContent = response.ok
      ? `Спорных элементов выгружено: ${data.items}`
      : `Ошибка: ${data.detail || response.status}`;
  } catch (error) { $('status').textContent = `Ошибка: ${error.message}`; }
};
$('recognizeView').onclick = async () => {
  if (!currentTask || !currentTask.scope_bbox_px) {
    $('status').textContent = 'Для этого листа не задана область проекции';
    return;
  }
  try {
    $('status').textContent = 'Распознаю выбранную проекцию…';
    const image = await fetch(currentTask.image_url).then(r => r.blob());
    const form = new FormData();
    form.append('file', image, `${currentTask.id}.png`);
    form.append('mode', 'structured');
    form.append('domain', 'drawing');
    form.append('view_bbox', currentTask.scope_bbox_px.join(','));
    const response = await fetch('/api/analyze', {method: 'POST', body: form});
    const data = await response.json();
    if (!response.ok) {
      $('status').textContent = `Ошибка распознавания: ${data.detail || response.status}`;
      return;
    }
    $('status').textContent = `Проекция: модулей ${data.modules?.length || 0}, дверей ${data.doors || 0}, ящиков ${data.drawers || 0}, quote ${data.quote_id || '—'}`;
  } catch (error) { $('status').textContent = `Ошибка: ${error.message}`; }
};
api('/api/annotation/tasks').then(data => { tasks = data.tasks || []; renderTasks(); })
  .catch(error => { $('tasks').textContent = `Ошибка: ${error.message}`; });
</script>
</body>
</html>"""


__all__ = ["router"]
