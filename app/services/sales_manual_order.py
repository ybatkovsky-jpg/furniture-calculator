"""Минимальный ручной ввод для sales-MVP и три расчётных варианта.

Интерфейс не создаёт второй расчётный движок: он преобразует форму в
модули sales_filling и вызывает существующий calculate_full_cost.
"""

from __future__ import annotations

from copy import deepcopy
from math import isfinite
from typing import Any

from app.services.sales_drawer_selection import (
    apply_drawer_selections,
    select_drawer_systems,
)
from app.services.sales_estimate import (
    default_sales_selection,
    estimate_sales_kitchen,
)
from app.services.sales_filling import propose_kitchen_filling

TIERS = {
    "standard": {
        "label": "Стандарт",
        "hinges": {
            "id": 124, "sku": "CAT-00124", "brand": "HETTICH",
            "name": "Петля Hettich накладная с доводчиком", "price": 357.0,
        },
        "lift": {
            "id": 375, "sku": "CAT-00375", "brand": "DTC",
            "name": "Подъемник DTC Top Stay SE (HK-XS) 2 рычага",
            "price": 1829.0,
        },
    },
    "premium": {
        "label": "Премиум",
        "hinges": {
            "id": 357, "sku": "CAT-00357", "brand": "BLUM",
            "name": "Петля Блюм накладная 110°", "price": 490.0,
        },
        "lift": {
            "id": 366, "sku": "CAT-00366", "brand": "BLUM",
            "name": "Поворотный подъемник HK-XS 2 рычага с доводчиком",
            "price": 3869.0,
        },
    },
    "vip": {
        "label": "VIP",
        "hinges": {
            "id": 361, "sku": "CAT-00361", "brand": "BLUM",
            "name": "Петля Блюм 155°", "price": 975.0,
        },
        "lift": {
            "id": 371, "sku": "CAT-00371", "brand": "BLUM",
            "name": "Поворотный подъемник HK top с доводчиком",
            "price": 7600.0,
        },
    },
}

MATERIALS = {
    "lamarty_evogloss": {
        "label": "LAMARTY однотон + EVOGLOSS 18 мм",
        "ldsp": {
            "id": 302, "sku": "CAT-00302", "name": "LAMARTY однотон",
            "price": 5100.0, "price_unit": "лист", "brand": "LAMARTY",
            "thickness_mm": 16, "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "facades": {
            "id": 306, "sku": "CAT-00306", "name": "EVOGLOSS 18мм",
            "price": 6800.0, "price_unit": "лист",
            "sheet_width_mm": 2800, "sheet_height_mm": 1220,
            "grain_locked": False,
        },
    },
    "tomlesdrev_evogloss": {
        "label": "ТОМЛЕСДРЕВ белый + EVOGLOSS 18 мм",
        "ldsp": {
            "id": 304, "sku": "CAT-00304", "name": "ТОМЛЕСДРЕВ белый",
            "price": 3600.0, "price_unit": "лист", "brand": "ТОМЛЕСДРЕВ",
            "thickness_mm": 16, "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "facades": {
            "id": 306, "sku": "CAT-00306", "name": "EVOGLOSS 18мм",
            "price": 6800.0, "price_unit": "лист",
            "sheet_width_mm": 2800, "sheet_height_mm": 1220,
            "grain_locked": False,
        },
    },
    "lamarty_acrylic": {
        "label": "LAMARTY однотон + акриловые фасады",
        "ldsp": {
            "id": 302, "sku": "CAT-00302", "name": "LAMARTY однотон",
            "price": 5100.0, "price_unit": "лист", "brand": "LAMARTY",
            "thickness_mm": 16, "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "facades": {
            "id": 0, "sku": "", "name": "ФАСАДЫ АКРИЛОВЫЕ 18ММ МАТОВЫЙ",
            "price": 6300.0, "price_unit": "м²",
        },
    },
}

MODULE_TYPES = {
    "lower_base": "lower_base",
    "drawer_base": "drawer_base",
    "upper_base": "upper_base",
    "upper_glass": "upper_glass",
    "penal": "penal",
    "lower_sink": "lower_sink",
    "lower_oven": "lower_oven",
    "open": "open",
}

ZONE_BY_ROOM = {
    "kitchen": "Кухня",
    "wardrobe": "Гардеробная",
    "bathroom": "Ванная",
    "storage": "Кабинет",
}


def _int(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label}: ожидается целое число")
    try:
        raw = float(value)
        if not isfinite(raw) or not raw.is_integer():
            raise ValueError("not integer")
        number = int(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: ожидается целое число") from exc
    if number < minimum or number > 100:
        raise ValueError(f"{label}: допустимо от {minimum} до 100")
    return number


def _positive(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label}: ожидается число")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: ожидается число") from exc
    if not isfinite(number) or number <= 0 or number > 10000:
        raise ValueError(f"{label}: недопустимый размер")
    return number


def build_modules(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    room_type = str(payload.get("room_type") or "kitchen")
    if room_type not in ZONE_BY_ROOM:
        raise ValueError("неизвестный тип помещения")
    rows = payload.get("modules")
    if not isinstance(rows, list) or not rows:
        raise ValueError("добавьте хотя бы один модуль")
    if len(rows) > 100:
        raise ValueError("допустимо до 100 модулей за один расчёт")
    modules = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError("модуль должен быть объектом")
        kind = str(row.get("type") or "lower_base")
        if kind not in MODULE_TYPES:
            raise ValueError(f"неизвестный тип модуля: {kind}")
        width = _positive(row.get("width"), "ширина")
        height = _positive(row.get("height"), "высота")
        depth = _positive(row.get("depth"), "глубина")
        doors = _int(row.get("doors", 0), "двери")
        drawers = _int(row.get("drawers", 0), "ящики")
        open_sections = _int(row.get("open_sections", 0), "открытые секции")
        shelves = _int(row.get("shelves", 0), "полки")
        opening = str(row.get("opening") or "hinged")
        if opening not in {"hinged", "gola", "push", "lift"}:
            raise ValueError(f"неизвестный способ открывания: {opening}")
        module_id = f"M{index + 1}"
        # Manual input means carcass height, excluding feet and countertop.
        # Mixed fronts share the envelope; never give both the full height.
        effective_height = height
        drawer_height = effective_height
        door_height_available = effective_height
        if open_sections:
            raise ValueError(
                f"{module_id}: открытые секции задавайте отдельным модулем "
                "«Открытый модуль», а не числом полок"
            )
        if drawers and doors:
            drawer_height = _positive(
                row.get("drawer_stack_height"), f"{module_id}: высота блока ящиков"
            )
            door_height_available = effective_height - drawer_height - 3
            if door_height_available <= 6:
                raise ValueError(f"{module_id}: ящики не оставляют места дверям")
        if kind == "open" and (doors or drawers):
            raise ValueError(f"{module_id}: открытый модуль без дверей и ящиков")
        if drawers and (drawer_height <= 3 * (drawers + 1) or width <= 6):
            raise ValueError(f"{module_id}: недостаточно места для фасадов ящиков")
        if doors and (width <= 3 * (doors + 1) or door_height_available <= 6):
            raise ValueError(f"{module_id}: недостаточно места для дверей")
        fronts = []
        if drawers:
            gap = 3.0
            part_height = (drawer_height - gap * (drawers + 1)) / drawers
            for number in range(drawers):
                fronts.append({
                    "id": f"{module_id}_r{number + 1}", "kind": "drawer",
                    "width_mm": round(width - 6, 1),
                    "height_mm": round(part_height, 1),
                    "storage_class": "shallow" if number == 0 else "deep",
                })
        if doors:
            gap = 3.0
            door_width = (width - gap * (doors + 1)) / doors
            door_height = door_height_available - gap * 2
            front_kind = "lift" if opening == "lift" else "hinged"
            for number in range(doors):
                front = {
                    "id": f"{module_id}_d{number + 1}", "kind": front_kind,
                    "width_mm": round(door_width, 1),
                    "height_mm": round(door_height, 1),
                }
                if kind == "upper_glass":
                    front["material"] = "glass"
                fronts.append(front)
        module = {
            "id": module_id, "kind": kind,
            "width_mm": width, "height_mm": height, "depth_mm": depth,
            "zone": "sink" if kind == "lower_sink" else (
                "cooking" if kind == "lower_oven" else "prep"
            ),
            "shelves": shelves,
            "fronts": fronts,
        }
        if kind == "upper_glass":
            module["shelf_kind"] = "glass"
        if room_type == "wardrobe":
            module["door_system"] = "hinged"
        if opening in {"gola", "push"}:
            module["handle_mode"] = opening
        modules.append(module)
    return modules, room_type


def _selection(material_key: str, tier: str) -> tuple[dict, dict, dict, dict]:
    if material_key not in MATERIALS:
        raise ValueError("неизвестный материал")
    choice = MATERIALS[material_key]
    _, hardware, price_book = default_sales_selection()
    materials = {
        "ldsp": deepcopy(choice["ldsp"]),
        "facades": deepcopy(choice["facades"]),
        "edge": {
            "id": 9, "sku": "CAT-00009", "name": "EGGER 0,8*19",
            "price": 34.0, "price_unit": "м", "brand": "EGGER",
        },
    }
    price_book = dict(price_book)
    price_book.update({
        "hdf": 1380.0, "countertop": 2500.0,
        "led_strip": 364.0, "led_power": 1171.0, "led_sensor": 1555.0,
        "led_profile": 1651.0, "gola_horizontal": 3550.0,
        "gola_vertical": 1835.0, "plinth": 1500.0,
        "ventilation_grille": 1000.0, "glass_shelf": 2500.0,
    })
    spec = TIERS[tier]
    hardware = dict(hardware)
    hardware["hinges"] = deepcopy(spec["hinges"])
    hardware["lift"] = deepcopy(spec["lift"])
    hardware.setdefault("glass_hinges", {
        "id": 115, "sku": "CAT-00115", "brand": "BOYARD",
        "name": "Петля Боярд для узкой алюм. Рамки (с доводчиком)",
        "price": 150.0,
    })
    hardware.setdefault("handles", {
        "id": 493, "sku": "CAT-00493", "name": "Ручка торцевая",
        "price": 550.0,
    })
    options = {"edge_round_m": True, "led_round_coil": True}
    return materials, hardware, price_book, options


def estimate_manual_order(payload: dict[str, Any]) -> dict[str, Any]:
    modules, room_type = build_modules(payload)
    material_key = str(payload.get("material") or "lamarty_evogloss")
    zone_type = ZONE_BY_ROOM[room_type]
    variants = {}
    for tier in ("standard", "premium", "vip"):
        filling = propose_kitchen_filling(deepcopy(modules), room_type=room_type)
        selections = select_drawer_systems(filling["modules"], tier=tier)
        apply_drawer_selections(filling["modules"], selections)
        materials, hardware, price_book, options = _selection(material_key, tier)
        result = estimate_sales_kitchen(
            modules, selected_materials=materials,
            selected_hardware=hardware, price_book=price_book,
            zone_type=zone_type, filling=filling, options=options,
        )
        lines = [{
            "kind": line.kind, "name": line.name,
            "quantity": line.quantity, "unit": line.unit,
            "unit_price": line.unit_price, "amount": line.amount,
            "sku": line.sku, "price_source": line.price_source,
        } for line in result.lines]
        variants[tier] = {
            "label": TIERS[tier]["label"],
            "cost_price": round(float(result.cost_breakdown.cost_price), 2),
            "final_cash": round(float(result.cost_breakdown.final_cash), 2),
            "final_noncash": round(float(result.cost_breakdown.final_noncash), 2),
            "can_issue_kp": bool(result.can_issue_kp),
            "missing_prices": list(result.missing_prices),
            "blocking_reasons": list(result.blocking_reasons),
            "unresolved": filling.get("unresolved"),
            "purpose_counts": filling.get("purpose_counts"),
            "purposes": {
                module["id"]: (
                    module.get("filling_proposal") or {}
                ).get("purpose")
                for module in filling["modules"]
            },
            "drawer_selections": selections,
            "lines": lines,
            "line_total": round(sum(line["amount"] for line in lines), 2),
            "lines_match": abs(
                sum(line["amount"] for line in lines)
                - float(result.cost_breakdown.cost_price)
            ) <= 0.02,
        }
    return {
        "room_type": room_type,
        "material": MATERIALS[material_key]["label"],
        "modules": modules,
        "variants": variants,
    }


SALES_MANUAL_HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Ручной ввод — SALES MVP</title>
<style>
body{font-family:system-ui,Arial,sans-serif;margin:24px;background:#f5f6f8;color:#1f2937}
h1{font-size:22px}.panel{background:white;border:1px solid #d7dce3;border-radius:8px;padding:16px;margin-bottom:16px}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #e5e7eb;padding:6px;text-align:left;font-size:13px}
input,select{padding:5px;font-size:13px}input[type=number]{width:70px}
button{padding:7px 12px;border:1px solid #c7ced8;border-radius:6px;background:white;cursor:pointer}
button.primary{background:#1f6feb;border-color:#1f6feb;color:white}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.card{background:white;border:1px solid #d7dce3;border-radius:8px;padding:12px}
.muted{color:#6b7280;font-size:12px}.err{color:#b91c1c;white-space:pre-wrap}
</style>
</head>
<body>
<h1>Ручной ввод заказа — три расчёта</h1>
<div class="panel">
  <label>Тип помещения:
    <select id="room_type">
      <option value="kitchen">Кухня</option>
      <option value="wardrobe">Гардеробная</option>
      <option value="bathroom">Ванная</option>
      <option value="storage">Шкаф / хранение</option>
    </select>
  </label>
  &nbsp; <label>Материалы:
    <select id="material">
      <option value="lamarty_evogloss">LAMARTY однотон + EVOGLOSS 18 мм</option>
      <option value="tomlesdrev_evogloss">ТОМЛЕСДРЕВ + EVOGLOSS 18 мм</option>
      <option value="lamarty_acrylic">LAMARTY + акриловые фасады</option>
    </select>
  </label>
  <p class="muted">Ш, В, Г — размеры корпуса без ножек и столешницы. Для смешанного модуля укажите высоту блока ящиков. Открытые секции добавляйте отдельным модулем.</p>
  <p class="muted">Таймер заполнения: <b id="timer">0</b> с. Цель — до 10 минут.</p>
  <table>
    <thead><tr>
      <th>Тип модуля</th><th>Ш</th><th>В</th><th>Г</th><th>Двери</th><th>Ящики</th>
      <th>Блок ящиков, мм</th><th>Полки</th><th>Открывание</th><th></th>
    </tr></thead>
    <tbody id="rows"></tbody>
  </table>
  <p>
    <button type="button" onclick="addRow()">+ модуль</button>
    <button type="button" class="primary" onclick="submitOrder()" id="submitBtn">Рассчитать 3 варианта</button>
  </p>
  <div id="status" class="muted"></div>
  <div id="error" class="err"></div>
</div>
<div id="results" class="grid"></div>
<script>
const MODULE_TYPES = [
  ["lower_base","Нижняя база"],["drawer_base","База с ящиками"],
  ["upper_base","Верхний шкаф"],["upper_glass","Верхний стеклянный"],
  ["penal","Пенал / шкаф"],["lower_sink","Тумба под мойку"],
  ["lower_oven","Тумба под духовку"],["open","Открытый модуль"]
];
function addRow(v={}){
  const tr=document.createElement('tr');
  const types=MODULE_TYPES.map(([k,l])=>`<option value="${k}" ${v.type===k?'selected':''}>${l}</option>`).join('');
  const opening=v.opening||'hinged';
  tr.innerHTML=`<td><select class="type">${types}</select></td>
    <td><input class="width" type="number" value="${v.width||600}"></td>
    <td><input class="height" type="number" value="${v.height||820}"></td>
    <td><input class="depth" type="number" value="${v.depth||560}"></td>
    <td><input class="doors" type="number" min="0" value="${v.doors??1}"></td>
    <td><input class="drawers" type="number" min="0" value="${v.drawers??0}"></td>
    <td><input class="drawer_stack_height" type="number" min="0" placeholder="если есть двери" value="${v.drawer_stack_height??''}"></td>
    <td><input class="shelves" type="number" min="0" value="${v.shelves??1}"></td>
    <td><select class="opening">
      <option value="hinged" ${opening==='hinged'?'selected':''}>Петли / ручки</option>
      <option value="gola" ${opening==='gola'?'selected':''}>GOLA</option>
      <option value="push" ${opening==='push'?'selected':''}>Push</option>
      <option value="lift" ${opening==='lift'?'selected':''}>Подъёмник</option>
    </select></td>
    <td><button type="button" onclick="this.closest('tr').remove()">×</button></td>`;
  document.getElementById('rows').appendChild(tr);
}
let started=performance.now();
let timerHandle=setInterval(()=>{document.getElementById('timer').textContent=Math.round((performance.now()-started)/1000)},500);
function collect(){
  return Array.from(document.querySelectorAll('#rows tr')).map(tr=>({
    type:tr.querySelector('.type').value,
    width:+tr.querySelector('.width').value,
    height:+tr.querySelector('.height').value,
    depth:+tr.querySelector('.depth').value,
    doors:+tr.querySelector('.doors').value,
    drawers:+tr.querySelector('.drawers').value,
    drawer_stack_height:+tr.querySelector('.drawer_stack_height').value,
    shelves:+tr.querySelector('.shelves').value,
    opening:tr.querySelector('.opening').value
  }));
}
async function submitOrder(){
  const error=document.getElementById('error'); error.textContent='';
  const button=document.getElementById('submitBtn'); button.disabled=true;
  try{
    const payload={room_type:document.getElementById('room_type').value,
      material:document.getElementById('material').value, modules:collect()};
    const response=await fetch('/api/sales/quote',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data=await response.json();
    if(!response.ok) throw new Error(data.detail||JSON.stringify(data));
    const elapsed=Math.round((performance.now()-started)/1000);
    clearInterval(timerHandle);
    document.getElementById('timer').textContent=elapsed;
    document.getElementById('status').textContent=`Готово за ${elapsed} с. Таймер заполнения остановлен.`;
    render(data);
  }catch(err){error.textContent=err.message||String(err)}finally{button.disabled=false}
}
function render(data){
  const root=document.getElementById('results'); root.innerHTML='';
  for(const key of ['standard','premium','vip']){
    const v=data.variants[key];
    const card=document.createElement('div'); card.className='card';
    card.innerHTML=`<h3>${v.label}</h3>
      <p>Себестоимость: <b>${v.cost_price.toLocaleString('ru-RU')} ₽</b><br>
      Наличные: ${v.final_cash.toLocaleString('ru-RU')} ₽<br>
      Безнал: ${v.final_noncash.toLocaleString('ru-RU')} ₽<br>
      Строк закупки: ${v.lines.length}; missing: ${v.missing_prices.length}<br>
      Наполнение: ${JSON.stringify(v.purpose_counts)}</p>
      <p class="muted">Предварительный расчёт. КП не утверждено.<br>Нерешённые требования: ${v.unresolved.length}</p>`;
    root.appendChild(card);
  }
}
addRow({type:'lower_base',width:600,height:820,depth:560,doors:2,drawers:0,shelves:1});
</script>
</body>
</html>"""
