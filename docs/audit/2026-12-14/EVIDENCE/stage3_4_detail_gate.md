# Этапы 3–4 — деталировка, совместный раскрой, блокировка КП

**Базовая линия:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Коммиты:** `ca7cf57` (финансовое ядро), `bb323a8` (строки КП), далее коммит этапов 3–4.
**Дата:** 2026-12-14

---

## 1. CORE-02 — деталировка в заказ

`product_from_result` теперь передаёт в `OrderProduct`:

- `parts` — все `Part` из `result.bom` (размеры, толщина, материал, текстура,
  кромка, количество);
- `sheet_prices` — цена листа по группе/декору из `result.lines`;
- `sheet_sizes` — формат листа из `result.nesting`;
- `grain_locked` — запрет поворота для текстурного ЛДСП.

Проверка: `exp_core.py` на базовом модуле:

```
product_from_result: parts=6 material_cost=5600.0 ...
joint_nesting groups=2
```

Было: `parts=0`, `joint_nesting groups=0`.

## 2. CORE-01 — совместный раскрой до цены

`calculate_order`:

1. собирает детали и цены листов;
2. вызывает `joint_nesting` **до** `calculate_cost`;
3. для заказа из 2+ изделий с деталями и ценами берёт
   `material_cost = Σ(листы × цена листа)`;
4. при отсутствии цены хотя бы одной группы — откат на сумму изделий
   с предупреждением и блокировкой КП;
5. `material_cost_override` удалён из API.

Проверка (`stage3_after.txt`), одна и та же тумба 600:

| n | Материал, ₽ | Листов | ЛДСП: деталей/листов/₽ | ХДФ: деталей/листов/₽ | Тех. отход, м² | Остаток, м² |
|---:|---:|---:|---|---|---:|---:|
| 1 | 6 980,00 | 2 | 5 / 1 / 5 600 | 1 / 1 / 1 380 | 0,0502 / 0,0114 | 3,0309 / 5,2926 |
| 2 | **6 980,00** | **2** | 10 / 1 / 5 600 | 2 / 1 / 1 380 | 0,1005 / 0,0227 | 1,0291 / 4,7893 |
| 3 | 12 580,00 | 3 | 15 / 2 / 11 200 | 3 / 1 / 1 380 | 0,1507 / 0,0341 | 4,0600 / 4,2859 |

Вывод: две тумбы стоят по материалу столько же, сколько одна (лист
делится), три — по трём листам, а не по `3 × 6 980`. Цена больше не
является суммой предварительных стоимостей изделий.

Технологические отходы (оценка по периметру реза) и полезный остаток
разделены; `sheet_area = parts_area + technological_waste + remnant`
(тест `test_joint_nesting_separates_waste_and_remnant`).

## 3. Этап 4 — блокировка некорректных КП

В `calculate_full_cost` добавлены блокирующие проверки:

| Условие | Причина в `blocking_reasons` |
|---|---|
| `unplaced` в `parts_nesting`/`nesting` | «Раскрой: N деталей не размещены…» |
| нет петель при дверях | «есть двери, но петли не выбраны» |
| нет ручек при дверях (кроме gola/push/lift) | «есть фасады, но ручки не выбраны» |
| есть ящики, нет системы ящиков | «есть ящики, но система ящиков не выбрана» |
| недопустимые габариты/детали | «Недопустимая геометрия…» |
| нет цены | `missing_prices` → `blocking_reasons` |
| цена ниже полных затрат | `below_cost` (существующая проверка) |

`OrderProduct`/`OrderTotals` наследуют блокировку; `GET /api/orders/{id}/kp`
и `POST /api/orders/{id}/approve` возвращают **409** с причинами.
Дополнительно проверяется `order_is_balanced` (сумма строк == итог).

Проверки:

- модуль 3000 мм: `parts_nesting.unplaced = 7`, всего 16 неразмещённых
  деталей → `can_issue_kp=False`, причина «Раскрой: 16 деталей не размещены…»;
- модуль с дверями без петель → `can_issue_kp=False`, «петли не выбраны»;
- полный модуль (материалы, фасады, петли, ручки, цены) → `can_issue_kp=True`;
- заказ из заблокированного изделия → `OrderTotals.can_issue_kp=False`.

## 4. Тесты

- `tests/test_joint_nesting_cost.py` — 3 теста (детали, совместный раскрой,
  отходы/остаток).
- `tests/test_kp_gate_completeness.py` — 4 теста (unplaced, петли, полный
  модуль, наследование в заказе).
- `tests/test_financial_core.py` — 10 тестов.
- Полный прогон: **1080 passed, 1 skipped**; `ruff check app` — чисто.

## 5. Закрытые дефекты

| ID | Статус | Доказательство |
|---|---|---|
| CORE-01 | VERIFIED | `test_joint_nesting_uses_sheets_not_sum_of_product_costs` |
| CORE-02 | VERIFIED | `test_product_carries_parts_and_sheet_prices`; `exp_core` parts=6 |
| CORE-06 | VERIFIED | `apply_order_totals` удалён; мутации входа нет |
| REC-01 | VERIFIED | `test_unplaced_part_blocks_kp`; 16 unplaced → 409 |

## 6. Что осталось

- BAZ-06: BOM всё ещё добавляет +4 мм к размеру детали (дно 604 при модуле
  600). Это следующий технологический блокер; затрагивает `bom.py` и
  ожидаемые размеры в тестах.
- BAZ-07: сверловка/отверстия.
- BAZ-01/02: job-контракт БАЗИС — зона `fix/bazis-reliability`.
- STO-05: владелец `web_quotes`.

## 7. Воспроизведение

```powershell
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe -m pytest -q tests\test_joint_nesting_cost.py tests\test_kp_gate_completeness.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\stage3_joint_numbers.py
```
