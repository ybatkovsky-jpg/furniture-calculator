# Фотореалистичные визуализации трёх комплектаций (Blender Cycles)

**Дата:** 2026-12-14 · **Ветка:** `integration/bazis-order-pipeline`
**Рабочая БД, библиотечные B3D и финансовая политика не изменялись.**

## 1. Материалы и текстуры

Текстуры — процедурные (не фотографии поставщиков), сгенерированы
`scripts/generate_bazis_textures.py` и лежат в `docs/bazis/textures/`.
Привязка к выбранным артикулам:

| Комплектация | ЛДСП | Фасад | Столешница |
|---|---|---|---|
| Стандарт | ТОМЛЕСДРЕВ белый (`CAT-00304`) — `ldsp_tomle_white` | ПВХ `CAT-00067` — `facade_pvc_white` | `countertop_graphite` |
| Премиум | LAMARTY однотон (`CAT-00302`) — `ldsp_lamarty_oak` | акрил матовый `CAT-00346` — `facade_acrylic_matte` | `countertop_graphite` |
| VIP | EGGER ЛДСП (`CAT-00001`) — `ldsp_egger_grey` | акрил глянец-металлик `CAT-00345` — `facade_acrylic_gloss` | `countertop_graphite` |

Также добавлены: кромка/ЛДВП-фон, металл `metal_brushed` для ручек и
петель, дерево пола, штукатурка стен, плитка фартука. Материалы Cycles —
Principled BSDF: шероховатость, металличность, покрытие и bump-карта по
текстуре; глянцевый фасад VIP имеет пониженную шероховатость и coat.

## 2. Сцена и освещение

`docs/bazis/blender/build_photoreal.py`:

- три вариантные геометрии `variant_{base,standard,comfort}_geometry.json`
  (56 панелей, реальные контуры, толщина, ориентация);
- 35 металлических прокси по текущей модели: 11 ручек и 24 чашки петель
  (ручки/петли не заменены прямоугольными «панелями», а показаны
  отдельными металлическими объектами);
- помещение: пол, задняя/левая/правая стены, фартук;
- освещение: потолочный softbox 70 Вт, оконный 160 Вт спереди-справа,
  мир 0,3; Cycles CPU, 32 сэмпла, denoise; 1280×800; камера 30 мм;
  AgX, экспозиция −1,5;
- три рендера с одной камеры/света, отличаются только материалами
  фактической спецификации.

## 3. Результаты

- `BAZIS_PHOTOREAL_base_2026-12-14.png` — Стандарт: белый ТОМЛЕСДРЕВ,
  белый ПВХ-фасад, тёмная столешница;
- `BAZIS_PHOTOREAL_standard_2026-12-14.png` — Премиум: дуб LAMARTY,
  матовый акрил, тёмная столешница;
- `BAZIS_PHOTOREAL_comfort_2026-12-14.png` — VIP: серый EGGER,
  глянцевый графитовый акрил, тёмная столешница.

## 4. Ограничения

- Текстуры процедурные: это визуализация цветов/фактур выбранных
  материалов, а не точные декоры поставщика. Для точного декора нужно
  заменить PNG в `docs/bazis/textures/` одноимённым файлом поставщика;
  привязка по артикулу сохраняется в `variant_*_construction.json`.
- Ручки/петли показаны металлическими прокси по `bounds_mm`; их точная
  геометрия в БАЗИС не выгружена (в дереве только габариты).
- Кромка показана материалом панели, отдельной геометрией не вынесена.
- Это визуализация вариантной JSON-конструкции; нативный B3D с заменой
  материалов не создавался (см. `BAZIS_VARIANTS_2026-12-14.md`).

## 5. Воспроизведение

```powershell
python scripts/generate_bazis_textures.py
python scripts/bazis_variant_export.py `
  --tree temp/kitchen/tree_elements.json `
  --db temp/kitchen/price_backfilled.db `
  --out-dir temp/kitchen/variants

blender -b --python docs/bazis/blender/build_photoreal.py -- `
  temp/kitchen/variants/variant_standard_geometry.json `
  docs/audit/2026-12-14/BAZIS_PHOTOREAL_standard_2026-12-14.png `
  --textures docs/bazis/textures --samples 32 --width 1280 --height 800
```
