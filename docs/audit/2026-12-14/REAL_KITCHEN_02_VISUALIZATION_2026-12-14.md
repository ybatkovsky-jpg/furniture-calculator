# REAL-KITCHEN-02: визуализация реального проекта

**Дата:** 2026-12-14 · **Ветка:** `integration/bazis-order-pipeline`
**Рабочая БД, библиотечные B3D и финансовая политика не изменялись.**

## 1. Что визуализируется

Визуализация строится по реконструкции `app/services/bazis_real_kitchen.py`:
8 модулей, **90 мебельных панелей** (54 ЛДСП 16 мм, 12 фасадов 19 мм,
8 ХДФ, 8 стеклянных элементов, 8 алюминиевых рамок витрин) и
**8 явно помеченных контекстных объектов** (холодильник, духовка,
варочная панель, вытяжка, столешница, фартук, мойка, смеситель).

Это не демонстрационный набор шкафов: использованы:

- полная визуализация из КП 29.06 (извлечена из PDF, 702×442);
- подтверждённые менеджером U1/U2/L1/L2;
- PRO100-деталировка (в т.ч. короба Tandem 526 мм для L3=600);
- все спорные размеры и допущения перечислены в
  `REAL_KITCHEN_02_COMPARISON.md`.

## 2. Декоры и артикулы

| Элемент | Источник | Артикул/код | Текстура |
|---|---|---|---|
| Корпус 16 мм | КП 29.06: ЛДСП Lamarty, белый; плита 16 мм | `CAT-00302` (проектная привязка, не запись в БД) | `ldsp_lamarty_white.png` — белый с мягкой текстурой |
| Фасад 19 мм | КП 29.06: МДФ Evogloss P101 Bianco | код декора `P101 Bianco`; артикул `CAT-00306/00307` (16/18 мм) **не подставлен** к 19-мм фасаду | `facade_evogloss_bianco.png` |
| Витрины | КП: тонкий алюминиевый профиль со стеклом | стекло 5 мм + алюминиевая рамка | `metal_brushed.png`, стекло Cycles |
| Столешница | КП, стр. 2: Grandex D315 | код `D315`; **контекст**, не в смете | `countertop_grandex_d315.png` |
| Фартук | исходная визуализация; **контекст** | — | `backsplash_teal.png` |
| Техника | исходная визуализация; **контекст** | — | `metal_brushed.png`, `appliance_black_glass.png` |

Текстуры процедурные, не фотографии поставщика: они передают цвет и
характер декора. Точный декор задан по КП/артикулу там, где он есть
(`CAT-00302`, `P101 Bianco`, `D315`); для 19-мм фасада цена 18-мм позиции
не применялась.

## 3. Сцена, свет и качество

`docs/bazis/blender/build_real_kitchen.py`:

- Cycles CPU, 40 сэмплов, denoise, AgX Medium High Contrast, 1280×800;
- помещение: пол, три стены, потолок, окно на левой стене;
- окно-ключ (холодный дневной свет), потолочный softbox, передний fill,
  LED-полоса 4000K под верхними шкафами;
- перспективная камера 41 мм для общего вида и 37 мм для левого ракурса;
- реальные контуры панелей, толщина, фаски 1,2 мм, UV-развёртка по
  локальной плоскости — текстуры правильно ориентированы и на
  вертикальных, и на горизонтальных деталях;
- стекло витрин — Cycles Principled с transmission 0,97; алюминиевые
  рамки и металлическая фурнитура — metallic;
- в кадр добавлена подпись: «Контекст: техника, столешница, фартук — не в
  смете мебели». Стол и стулья из исходной фотографии **не добавлялись**,
  чтобы не выдавать отсутствующую в спецификации мебель за проект.

## 4. Файлы

- `REAL_KITCHEN_02_main_2026-12-14.png` — общий вид (справа-спереди);
- `REAL_KITCHEN_02_left_2026-12-14.png` — вид слева, с блоком холодильника
  и витринами;
- `temp/real_kitchen/reconstruction_v5/real_kitchen_geometry.json` —
  геометрия (временный артефакт);
- `temp/real_kitchen/real_kitchen.blend` — сцена Blender (временный
  артефакт, не публикуется).

Проверка геометрии: **98 панелей** (90 мебельных + 8 контекстных),
0 ошибок габаритов. Тест `tests/test_bazis_real_kitchen_render.py`
проверяет наличие текстур, скрипта, подписи, файлов изображений и
разрешение 1280×800.

## 5. Воспроизведение

```powershell
python scripts/generate_bazis_textures.py
python scripts/bazis_real_kitchen.py `
  --db temp/kitchen/price_backfilled_policy1.db `
  --out-dir temp/real_kitchen/reconstruction_v5

& 'C:\Program Files\Blender Foundation\Blender 4.5\blender.exe' `
  -b --python docs/bazis/blender/build_real_kitchen.py -- `
  temp/real_kitchen/reconstruction_v5/real_kitchen_geometry.json `
  docs/audit/2026-12-14/REAL_KITCHEN_02_main_2026-12-14.png `
  --textures docs/bazis/textures --samples 40 --width 1280 --height 800 --view main

& 'C:\Program Files\Blender Foundation\Blender 4.5\blender.exe' `
  -b --python docs/bazis/blender/build_real_kitchen.py -- `
  temp/real_kitchen/reconstruction_v5/real_kitchen_geometry.json `
  docs/audit/2026-12-14/REAL_KITCHEN_02_left_2026-12-14.png `
  --textures docs/bazis/textures --samples 40 --width 1280 --height 800 --view left
```
