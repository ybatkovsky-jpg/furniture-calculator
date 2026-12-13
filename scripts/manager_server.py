"""Локальный интерфейс менеджера для подтверждения структуры мебели.

Запуск: .venv\\Scripts\\python.exe scripts/manager_server.py
UI: http://127.0.0.1:8013/
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

BASE = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02\experiment")
PROPOSALS = BASE / "STRUCTURE_PROPOSALS.json"
CONFIRMED = BASE / "CONFIRMED_STRUCTURE.json"
app = FastAPI(title="Furniture structure manager")
STATE: dict[str, Any] = {}


def load() -> dict[str, Any]:
    global STATE
    if not STATE:
        raw = json.loads(PROPOSALS.read_text(encoding="utf-8"))
        active = raw["proposals"][0]
        STATE = {"active": active["name"], "upper": active["upper"], "lower": active["lower"],
                 "assumptions": raw.get("notes", [])}
    return STATE


class Edit(BaseModel):
    action: str
    id: str | None = None
    field: str | None = None
    value: Any = None
    ids: list[str] | None = None


@app.get("/api/state")
def state() -> dict:
    return load()


@app.post("/api/edit")
def edit(payload: Edit) -> dict:
    state = load()
    modules = {m["id"]: m for m in state["upper"] + state["lower"]}
    if payload.action == "set" and payload.id in modules and payload.field:
        modules[payload.id][payload.field] = payload.value
    elif payload.action == "delete" and payload.id:
        state["upper"] = [m for m in state["upper"] if m["id"] != payload.id]
        state["lower"] = [m for m in state["lower"] if m["id"] != payload.id]
    elif payload.action == "add":
        state["lower"].append({"id": payload.id or f"L{len(state['lower']) + 1}", "type": "lower_base",
                               "library_width_mm": 600, "height_mm": 820, "depth_mm": 560,
                               "facades": 1, "drawers": 0, "confidence": 0.0,
                               "evidence": ["manager added"], "bbox": []})
    elif payload.action == "merge" and payload.ids:
        selected = [modules[i] for i in payload.ids if i in modules]
        if len(selected) >= 2:
            first = selected[0]
            first["id"] = "M" + "".join(i.replace("L", "").replace("U", "") for i in payload.ids)
            first["library_width_mm"] = min(1200, sum(int(m.get("library_width_mm", 0)) for m in selected))
            first["facades"] = sum(int(m.get("facades", 0)) for m in selected)
            first["drawers"] = sum(int(m.get("drawers", 0)) for m in selected)
            first["confidence"] = 0.5
            state["upper"] = [m for m in state["upper"] if m["id"] not in payload.ids] + ([first] if first in state["upper"] else [])
            state["lower"] = [m for m in state["lower"] if m["id"] not in payload.ids] + ([first] if first in state["lower"] else [])
    elif payload.action == "split" and payload.id in modules:
        source = modules[payload.id]
        width = int(source.get("library_width_mm", 600))
        left = dict(source); left["id"] = payload.id + "a"; left["library_width_mm"] = max(300, width // 2)
        right = dict(source); right["id"] = payload.id + "b"; right["library_width_mm"] = max(300, width - width // 2)
        if source in state["lower"]:
            state["lower"] = [m for m in state["lower"] if m["id"] != payload.id] + [left, right]
        else:
            state["upper"] = [m for m in state["upper"] if m["id"] != payload.id] + [left, right]
    return state


@app.post("/api/confirm")
def confirm() -> dict:
    state = load()
    payload = {"status": "confirmed_by_manager", "modules": state["upper"] + state["lower"],
               "assumptions": state.get("assumptions", []),
               "note": "Перед БАЗИС проверить размеры; абсолютный масштаб не подтверждён"}
    CONFIRMED.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"saved": str(CONFIRMED), "modules": len(payload["modules"])}


HTML = """<!doctype html><html lang=ru><meta charset=utf-8>
<title>Структура кухни</title><style>
body{font-family:Arial;margin:24px} table{border-collapse:collapse}th,td{border:1px solid #ccc;padding:6px}
input{width:70px}button{margin:2px} #msg{color:#060}
</style><h2>Подтверждение структуры</h2>
<p>Измените ширину/тип/фасады, объедините или удалите модуль. Затем «Подтвердить».</p>
<table id=t><thead><tr><th>ID</th><th>Тип</th><th>Ширина</th><th>Высота</th><th>Фасады</th><th>Ящики</th><th></th></tr></thead><tbody></tbody></table>
<p><button onclick=add()>Добавить нижний</button> <button onclick=confirmAll()>Подтвердить структуру</button></p>
<pre id=msg></pre><script>
let S;
async function load(){S=await (await fetch('/api/state')).json();draw();}
function draw(){let b=document.querySelector('#t tbody');b.innerHTML='';
 [...S.upper,...S.lower].forEach(m=>{let tr=document.createElement('tr');
  tr.innerHTML=`<td>${m.id}</td><td><input id=type_${m.id} value="${m.type||''}"></td>
  <td><input id=w_${m.id} type=number value="${m.library_width_mm||0}"></td><td><input id=h_${m.id} type=number value="${m.height_mm||0}"></td>
  <td><input id=f_${m.id} type=number value="${m.facades||0}"></td><td><input id=d_${m.id} type=number value="${m.drawers||0}"></td>
  <td><button onclick="save('${m.id}')">Сохранить</button><button onclick="del('${m.id}')">Удалить</button><button onclick="split('${m.id}')">Разделить</button><button onclick="merge('${m.id}')">Объединить</button></td>`;
  b.appendChild(tr);});}
async function post(a){let r=await fetch('/api/edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(a)});S=await r.json();draw();}
function val(id,p){return document.querySelector('#'+p+'_'+id).value}
async function save(id){for(let [f,p] of [['type','type'],['library_width_mm','w'],['height_mm','h'],['facades','f'],['drawers','d']]) await post({action:'set',id,field:f,value:f==='type'?val(id,p):Number(val(id,p))});document.querySelector('#msg').textContent='Сохранено '+id;}
async function del(id){await post({action:'delete',id});document.querySelector('#msg').textContent='Удалён '+id;}
async function split(id){await post({action:'split',id});document.querySelector('#msg').textContent='Разделён '+id;}
async function merge(id){let other=prompt('ID второго модуля'); if(other) await post({action:'merge',ids:[id,other]});}
async function add(){await post({action:'add',id:'L'+(Math.random()*1000|0)});}
async function confirmAll(){let r=await fetch('/api/confirm',{method:'POST'});document.querySelector('#msg').textContent=JSON.stringify(await r.json());}
load();
</script></html>"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return HTML


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8013)
