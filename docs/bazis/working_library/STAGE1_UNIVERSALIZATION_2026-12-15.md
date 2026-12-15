# Этап 1. Универсализация конвейера

Рабочая БД, финансовая политика и библиотечные оригиналы не изменялись.

## 1. Убраны зависимости от L1–L4, U1–U3, T1

- `bazis_working_library.py`: вместо таблицы крепежа по идентификаторам
  модулей используется единая таблица видов листьев `HARDWARE_LEAF_RULES`;
  количество Tandem определяется по числу коробов ящиков в геометрии, а не
  по `module_id == "L3"`.
- `bazis_library_visual.py`: порядок модулей не задан константой; он
  берётся из переданного словаря, название проекта — параметр.
- `bazis_working_library.py`: `library_tree_to_spec` и
  `combined_library_spec` принимают `project_name`/`construction_id`;
  название REAL-KITCHEN-02 осталось только в конкретном скрипте-сборщике.
- Legacy-модули `bazis_real_kitchen_*` не используются новым универсальным
  конвейером; они сохранены для воспроизводимости прежних артефактов.

## 2. Универсальный каталог типов

`app/services/bazis_type_catalog.py` строит каталог из `library.json`:
типы (`lower_base`, `lower_oven`, `lower_drawers`, `lower_sink`,
`upper_glass`, `upper`, `tall_fridge`), размеры/элементы, историю
адаптации и допустимые операции. Диапазоны адаптации — наблюдаемые
размеры плюс история `source_construction`; ничего не подгонялось.
Экспорт: `CONSTRUCTION_TYPE_CATALOG_2026-12-15.json`.

## 3. Web-приёмка привязана к заказу и снимку

`app/services/bazis_order_registry.py` обнаруживает заказы и версии
снимков из `ORDER_CONFIGURATIONS_*.json`. Web-маршруты:

- `/orders/{order_id}/snapshots/{snapshot_id}/acceptance` — страница;
- `/api/orders/{order_id}/snapshots/{snapshot_id}/acceptance` — JSON;
- `/api/orders/{order_id}/snapshots` — список версий;
- активы снимка — `/api/orders/{order_id}/snapshots/{snapshot_id}/acceptance/asset/{name}`.

Прежний `/working-library/acceptance` оставлен как совместимый вход и
разрешает заказ/снимок в реестре. В ответе всегда есть `order_id`,
`snapshot_id`, `snapshot_file`, `order_version`; неизвестный снимок даёт
404. Все данные читаются из выбранного снимка, а не из глобального файла.

## Проверка

```powershell
.venv\Scripts\python.exe scripts\build_order_registry.py
.venv\Scripts\python.exe scripts\export_type_catalog.py
.venv\Scripts\python.exe -m pytest tests\test_universal_catalog.py `
  tests\test_web_acceptance.py tests\test_working_library.py -q
```

Каталог и реестр — данные; изменение формул и коэффициентов не выполнялось.
