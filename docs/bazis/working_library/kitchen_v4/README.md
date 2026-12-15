# REAL-KITCHEN-02 версия 4: единая кухня

Дата: 2026-12-15. Восемь модулей `L1, L2, L3, L4, U1, U2, U3, T1`
собраны из фактических B3D `*_v6.b3d` в единый файл
`REAL_KITCHEN_02_v4.b3d` и Blender-сцену.

## Фактическое расположение

| Модуль | X, мм | Y, мм | Ш×В×Г, мм |
|---|---:|---:|---|
| T1 | 0 | 0 | 700×2470×600 |
| U1 | 700 | 1500 | 700×720×350 |
| U2 | 1800 | 1500 | 900×720×350 |
| U3 | 2700 | 1500 | 1100×720×350 |
| L1 | 700 | 0 | 700×820×560 |
| L2 | 1400 | 0 | 800×820×560 |
| L3 | 2200 | 0 | 600×820×560 |
| L4 | 2800 | 0 | 1000×820×560 |

Координаты взяты из `bazis_real_kitchen.MODULES` и совпадают с
фактической компоновкой REAL-KITCHEN-02. В едином B3D блоки названы
`KIT_T1`, `KIT_U1`, …; всего 107 панелей.

## Реальные артикулы комплектаций

Материалы Blender-сцены названы артикулами действующего прайса:

| Роль | Стандарт | Премиум | VIP |
|---|---|---|---|
| Корпус 16 мм | CAT-00302 | CAT-00303 | CAT-00001 |
| Фасады 18 мм | CAT-00306 | CAT-00346 | CAT-00344 |
| Фасады 16 мм | CAT-00307 | CAT-00307 | CAT-00307 |
| ХДФ | CAT-00305 | CAT-00305 | CAT-00305 |
| Стекло | CAT-00108 | CAT-00108 | CAT-00108 |
| Петли | CAT-00109 | CAT-00112 | CAT-00361 |
| Tandem 500 | CAT-00429 | CAT-00429 | CAT-00429 |

Полные списки статей и финансовые блоки — в
`KITCHEN_V4_ASSEMBLY_2026-12-15.json`; геометрия для Blender —
`KITCHEN_V4_BLENDER_GEOMETRY_2026-12-15.json`.

## Файлы

* `REAL_KITCHEN_02_v4.b3d` — единая сборка восьми модулей;
* `REAL_KITCHEN_02_v4.blend` — три коллекции `base_Стандарт`,
  `standard_Премиум`, `comfort_VIP` с фактической геометрией;
* `REAL_KITCHEN_02_v4_preview.png` — фронтальный предпросмотр;
* `build_kitchen_v4_blender.py` — воспроизводимая сборка Blender-сцены;
* `KITCHEN_V4_ASSEMBLY_2026-12-15.json` — манифест сборки и артикулы.

## Проверка

```powershell
.venv\Scripts\python.exe scripts\real_kitchen_kitchen_v4_assembly.py
& 'C:\Program Files\Blender Foundation\Blender 4.5\blender.exe' `
  --background --python `
  docs\bazis\working_library\kitchen_v4\build_kitchen_v4_blender.py -- `
  docs\bazis\working_library\kitchen_v4\KITCHEN_V4_BLENDER_GEOMETRY_2026-12-15.json `
  docs\bazis\working_library\kitchen_v4\REAL_KITCHEN_02_v4.blend `
  docs\bazis\working_library\kitchen_v4\REAL_KITCHEN_02_v4_preview.png
```
