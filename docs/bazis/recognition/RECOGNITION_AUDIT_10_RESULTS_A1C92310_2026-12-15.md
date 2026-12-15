# Аудит распознавания на 10 страницах альбома

Источник результата: `docs\bazis\recognition\RECOGNITION_RUN_10_A1C92310_2026-12-15.json`. Prompt прогона: `a1c92310`. Текущий prompt после правки: `a1c92310`.

| Поле | Измерено | Точно | Точность | Средняя ошибка | Максимум |
|---|---:|---:|---:|---:|---:|
| width | 8 | 8 | 1.0 | 0.0 | 0.0 |
| doors | 10 | 4 | 0.4 | 1.7 | 4 |
| drawers | 5 | 5 | 1.0 | 0.0 | 0 |
| modules | 6 | 4 | 0.6667 | 0.6667 | 3 |
| shelves | 3 | 3 | 1.0 | 0.0 | 0 |
| niches | 6 | 6 | 1.0 | 0.0 | 0 |
| materials | 5 | 3 | 0.6 | 0.4 | 1 |

Зона: {'measured': 8, 'exact': 8, 'exact_rate': 1.0}.

Ограничения исходных данных: поля, которые эталон не содержит, не оцениваются. Для 5 страниц с брифом собственника нет эталонов модулей/ящиков/полок/ниш/материалов. Baseline-прогон выполнялся до добавления niches/uncertain_fields; текущая схема их уже содержит, требуется повторный прогон. Полки в парсере по умолчанию 0.

| Страница | Статус эталона | Ширина | Двери | Ящики | Модули | Полки | Ниши | Материалы | Ошибки |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 0001 | confirmed_owner | 1650 | 2 | 0 | 2 | 0 | 0 | 3 | width:0.0, doors:0 |
| 0002 | confirmed_owner | 4860 | 12 | 0 | 11 | 0 | 0 | 5 | width:0.0, doors:3 |
| 0003 | agent_reviewed | 1750 | 6 | 6 | 2 | 0 | 0 | 2 | width:0.0, doors:0, drawers:0, modules:0, niches:0, materials:0 |
| 0004 | confirmed_owner | 1830 | 1 | 0 | 1 | 0 | 0 | 3 | width:0.0, doors:1 |
| 0005 | agent_reviewed | 3080 | 3 | 0 | 3 | 0 | 0 | 3 | width:0.0, doors:3, drawers:0, modules:3, shelves:0, niches:0, materials:1 |
| 0006 | agent_reviewed | 3200 | 4 | 4 | 1 | 0 | 0 | 2 | width:0.0, doors:4, drawers:0, modules:0, shelves:0, niches:0, materials:0 |
| 0007 | agent_reviewed | 1600 | 3 | 0 | 3 | 0 | 0 | 4 | width:0.0, doors:0, modules:0, niches:0, materials:0 |
| 0008 | confirmed_owner | 2200 | 0 | 0 | 0 | 0 | 0 | 3 | width:0.0, doors:0, drawers:0, modules:0, shelves:0, niches:0 |
| 0010 | agent_reviewed | 0 | 0 | 0 | 0 | 0 | 0 | 0 | doors:3, drawers:0, modules:1, niches:0, materials:1 |
| 0011 | confirmed_owner | 0 | 0 | 0 | 0 | 0 | 0 | 0 | doors:3 |
