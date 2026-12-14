"""Менеджер заказа: несколько изделий, общие рейсы/замер, КП и Excel.

Запуск: .venv\\Scripts\\python.exe scripts/order_manager_server.py
UI: http://127.0.0.1:8015/
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.order_calc import OrderProduct, calculate_order
from app.services.order_export import kp_markdown, write_excel

app = FastAPI(title="Furniture order manager")
STATE: dict[str, Any] = {"products": [], "trips": 1, "pickup": False, "delivery_override": None,
                         "measurement": 2500.0}
OUT = Path(r"C:\Users\Public\FurnitureCalculator\ORDER_MANAGER")


class ProductIn(BaseModel):
    name: str
    room: str = ""
    material: float = 0
    edge: float = 0
    facade: float = 0
    hardware: float = 0
    countertop: float = 0


class SettingsIn(BaseModel):
    trips: int | None = None
    pickup: bool | None = None
    delivery_override: float | None = None
    measurement: float | None = None


def order():
    products = [OrderProduct(
        id=f"P{i:02d}", name=p["name"], room=p["room"], material_cost=p["material"],
        edge_cost=p["edge"], facade_cost=p["facade"], hardware_cost=p["hardware"],
        countertop_cost=p["countertop"]) for i, p in enumerate(STATE["products"], 1)]
    return calculate_order(
        products, trips=STATE["trips"], pickup=STATE["pickup"],
        delivery_override=STATE["delivery_override"], measurement_fee=STATE["measurement"],
    )


@app.get("/api/order")
def get_order() -> dict:
    return order().as_dict() if STATE["products"] else {"products": [], "shared": []}


@app.post("/api/product")
def add_product(payload: ProductIn) -> dict:
    STATE["products"].append(payload.model_dump())
    return get_order()


@app.delete("/api/product/{index}")
def delete_product(index: int) -> dict:
    if 0 <= index < len(STATE["products"]):
        STATE["products"].pop(index)
    return get_order()


@app.post("/api/settings")
def settings(payload: SettingsIn) -> dict:
    data = payload.model_dump(exclude_none=True)
    STATE.update(data)
    return get_order()


@app.get("/api/kp")
def kp() -> dict:
    return {"markdown": kp_markdown(order())} if STATE["products"] else {"error": "no_products"}


@app.get("/api/excel")
def excel() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    path = write_excel(order(), OUT / "order.xlsx") if STATE["products"] else None
    return {"path": str(path)} if path else {"error": "no_products"}


HTML = """<!doctype html><html lang=ru><meta charset=utf-8><title>Заказ</title>
<style>body{font-family:Arial;margin:24px}input{width:110px}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:5px}</style>
<h2>Заказ из нескольких изделий</h2>
<p>Изделие: <input id=name placeholder=Название> <input id=room placeholder=Помещение>
<input id=material type=number placeholder=материал> <input id=edge type=number placeholder=кромка>
<input id=facade type=number placeholder=фасад> <input id=hardware type=number placeholder=фурнитура>
<button onclick=add()>Добавить</button></p>
<p>Рейсы <input id=trips type=number value=1> <label><input id=pickup type=checkbox> самовывоз</label>
<button onclick=settings()>Пересчитать</button></p>
<pre id=out></pre><script>
async function post(url,data){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});return r.json()}
async function show(){const r=await fetch('/api/order');document.querySelector('#out').textContent=JSON.stringify(await r.json(),null,2)}
async function add(){await post('/api/product',{name:document.querySelector('#name').value,room:document.querySelector('#room').value,material:+document.querySelector('#material').value,edge:+document.querySelector('#edge').value,facade:+document.querySelector('#facade').value,hardware:+document.querySelector('#hardware').value});show()}
async function settings(){await post('/api/settings',{trips:+document.querySelector('#trips').value,pickup:document.querySelector('#pickup').checked});show()}
show();</script></html>"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return HTML


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8015)
