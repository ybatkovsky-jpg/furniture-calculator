# Экспорт геометрии БАЗИС → JSON → Blender

**Дата:** 2026-12-14 · **Ветка:** `integration/bazis-order-pipeline`
**Рабочая БД, библиотечные B3D и оригиналы не изменялись.**

## 1. Что проверено в API БАЗИС

Справка `Script.chm` (2022.12.21.36090, извлечена в `temp/bazis_script_help`)
подтверждает:

| Возможность | API | Что даёт |
|---|---|---|
| Контур панели | `Panel.Contour` → `Contour2D.Objects[k]` → `Elem2D.AsLine()` → `Line2D.Pos1/Pos2` | реальные точки в локальной плоскости панели |
| Толщина | `Panel.Thickness` | мм |
| Габарит в модели | `Object3.GabMin/GabMax` | мировые координаты |
| Ориентация | `Object3.ToGlobal(NewVector(...))` | начало и три локальные оси в глобальной СК |

`AsLine()` — именно метод (со скобками): без скобок Script API возвращает
значение, а не линию, и точки контура молча теряются. Это проверено на
реальной выгрузке: с `AsLine` получено 62 набора точек, без скобок — 0.

## 2. Что изменено в шлюзе

`docs/bazis/scripts/gateway_v2.ps1`:

- `build_tree` и `tree` выгружают у объектов `bounds_mm`, `gx/gy/gz`,
  `transform` (начало + оси через `ToGlobal`) и `contour_points`
  (сегменты `Pos1→Pos2` реального контура);
- `result.panels` дополнительно содержит `gx2/gy2/gz2` (GabMax),
  `transform` и `contour_points`;
- синтаксис проверен `Parser::ParseFile`; временный шлюз остановлен после
  выгрузки, BAZIS-процессов не осталось.

## 3. Фактическая выгрузка тестовой кухни

Из `stage4_test_kitchen_geometry.b3d` (пять проверенных 650-модулей)
операцией `tree` получено:

- 1688 объектов дерева;
- 72 объекта с геометрией: **72 с `bounds_mm`**, **72 с `transform`**;
- у 56 листовых панелей: **56 с проверенной ориентацией `api_ToGlobal`**,
  **56 с реальными элементами контура `api_contour_elements`** (линии и,
  при наличии, дуги; разрывы и неподдержанные элементы не склеиваются);
- 15 профилей и 1 внешняя заводская система ящиков в сетки панелей не
  попадают (вынесены в `profiles` и `factory_systems`).

## 4. Промежуточный JSON

`app/services/bazis_blender_geometry.py` + `scripts/bazis_blender_export.py`.

```powershell
python scripts/bazis_blender_export.py `
  --tree temp/kitchen/tree_elements.json `
  --tiers temp/kitchen/tiers.json --tier standard --layout kitchen `
  --out docs/bazis/blender/kitchen_geometry_2026-12-14.json
```

Каждая панель в JSON содержит:

```json
{
  "id": "panel-model.1.1.1.1.0",
  "path": "model.1.1.1.1.0",
  "contour": [[0, 0], [520, 0], [520, 704], [0, 704]],
  "contour_source": "api_contour_points",
  "thickness_mm": 16,
  "transform": {
    "origin": [16, 100, 30],
    "x": [0, 0, 1], "y": [0, 1, 0], "z": [-1, 0, 0],
    "orientation_source": "api_ToGlobal",
    "orientation_confidence": "verified_by_cad_api"
  },
  "material": {
    "cad_material": "ЛДСП 16мм / LDSP/16",
    "price_material": "LAMARTY однотон",
    "article": "CAT-00302",
    "price_item_id": 302,
    "material_source": "tier_material"
  },
  "mesh": {"vertices": [], "faces": []},
  "bounds_mm": {"min": [], "max": [], "size": []}
}
```

Это не габаритная коробка: вершины строятся из контура панели, extruded на
толщину, затем переносятся осями `transform` в мировые координаты. Если
точек контура нет у непрямоугольной панели или ориентация не подтверждена,
панель не подменяется коробкой — она попадает в `skipped` с причиной.

## 5. Построение в Blender

`docs/bazis/blender/build_scene.py`:

```powershell
blender -b --python docs/bazis/blender/build_scene.py -- `
  docs/bazis/blender/kitchen_geometry_2026-12-14.json `
  temp/kitchen/kitchen.blend --views temp/kitchen/views
```

Проверено на Blender 4.5.10 LTS:

- построено **56 meshes**, пропущено 0, заводская система ящиков 1;
- сцена сохранена, `BAZIS_BLENDER_VALIDATE errors=0`;
- три технических ракурса: `BAZIS_KITCHEN_FRONT_2026-12-14.png`,
  `BAZIS_KITCHEN_TOP_2026-12-14.png`, `BAZIS_KITCHEN_ISO_2026-12-14.png`
  (компоновка и проверка — `BAZIS_VISUALIZATION_2026-12-14.md`).

JSON-пример: `docs/bazis/blender/kitchen_geometry_2026-12-14.json`.

## 6. Ограничения

- Дуги контура (`AsArc`) разбиваются в точки с сохранением центра, радиуса
  и направления; неподдержанные элементы и разрывы не теряются молча —
  панель уходит в `skipped` с причиной.
- Отверстия/пазы выгружены в дерево (`holes`, `cuts`), но в сеть не
  вырезаются: задача была — контур, толщина, координаты, ориентация,
  материал.
- Материал в Blender — цвет по имени позиции (Principled BSDF), без текстур
  и без геометрии кромки.
