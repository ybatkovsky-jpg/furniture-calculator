# Неподтверждённые позиции БАЗИС: разбор 53

Источник: `tiers.json` (базовая комплектация `base`). Всего неподтверждённых: **53** (missing 53 + unverified quantities 0).

Классы:

- 1. Действительно отсутствующие цены: **7**.
- 2. Существующие цены без сопоставления: **2**.
- 3. Неподтверждённые количества: **18**.
- 4. Несовместимые материалы: **21**.
- 5. Технологические операции: **5**.

Правило: ни одна строка не получает нулевую цену. Если цена в прайсе есть, но сопоставление не подтверждено, показаны реальные кандидаты; повторно цена не запрашивается.

## Сводка по уникальным позициям

| Позиция | Класс | Причина | Вхождений |
|---|---|---|---:|
| Газлифт лв / GLL | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт лв, вращение | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт лв, опора | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт лв, поворот | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт лв, подъем | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт пр / GLR | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт пр, вращение | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт пр, опора | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт пр, поворот | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Газлифт пр, подъем | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Демпфер силиконовый / DS | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Евровинт 7х50 | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Евровинт 7х50 / EK-7x50 | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Евровинт 7х50 х50 | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Короб ящика H120 | `material_incompatible` | `drawer_component_candidate` | 1 |
| Короб ящика Н120 | `material_incompatible` | `drawer_component_candidate` | 3 |
| Короб ящика Н120 / KB/120 | `material_incompatible` | `drawer_component_candidate` | 1 |
| Короб ящика х500 | `material_incompatible` | `drawer_component_candidate` | 1 |
| Кромка в ТОН / K04x43-S/ST | `missing_price` | `no_exact_price_match` | 4 |
| ЛДВП 04мм / LDVP/04 | `missing_price` | `no_exact_price_match` | 3 |
| Опора | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Панель | `material_incompatible` | `profile_candidate` | 14 |
| Профиль1 | `material_incompatible` | `profile_candidate` | 1 |
| Столешница 38мм / ST/38 | `price_not_mapped` | `no_exact_price_match` | 2 |
| Уголок / UCZMF | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| Уголок х50 | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| ШВ Газлифты-А | `quantity_unverified` | `hardware_purchase_quantity_unverified` | 1 |
| ШВ Стенка | `technology_operation` | `edge_list_unverified` | 2 |
| ШН Стенка | `technology_operation` | `edge_list_unverified` | 1 |
| ШП Стенка корпус | `technology_operation` | `edge_list_unverified` | 2 |

## 1. Действительно отсутствующие цены — 7

| Позиция | Причина | Кол-во | Цена-кандидат (прайс) | Прошлые сметы |
|---|---|---|---|---|
| Кромка в ТОН / K04x43-S/ST | `no_exact_price_match` | — | — | — |
| Кромка в ТОН / K04x43-S/ST | `no_exact_price_match` | — | — | — |
| ЛДВП 04мм / LDVP/04 | `no_exact_price_match` | — | — | — |
| Кромка в ТОН / K04x43-S/ST | `no_exact_price_match` | — | — | — |
| Кромка в ТОН / K04x43-S/ST | `no_exact_price_match` | — | — | — |
| ЛДВП 04мм / LDVP/04 | `no_exact_price_match` | — | — | — |
| ЛДВП 04мм / LDVP/04 | `no_exact_price_match` | — | — | — |

## 2. Существующие цены без сопоставления — 2

| Позиция | Причина | Кол-во | Цена-кандидат (прайс) | Прошлые сметы |
|---|---|---|---|---|
| Столешница 38мм / ST/38 | `no_exact_price_match` | — | Столешница ЛДСП — 10000.0 ₽/шт (ID 496) | — |
| Столешница 38мм / ST/38 | `no_exact_price_match` | — | Столешница ЛДСП — 10000.0 ₽/шт (ID 496) | — |

## 3. Неподтверждённые количества — 18

| Позиция | Причина | Кол-во | Цена-кандидат (прайс) | Прошлые сметы |
|---|---|---|---|---|
| Евровинт 7х50 х50 | `hardware_purchase_quantity_unverified` | — | — | — |
| Евровинт 7х50 / EK-7x50 | `hardware_purchase_quantity_unverified` | — | — | — |
| Евровинт 7х50 | `hardware_purchase_quantity_unverified` | — | — | — |
| Уголок х50 | `hardware_purchase_quantity_unverified` | — | — | — |
| Уголок / UCZMF | `hardware_purchase_quantity_unverified` | — | — | — |
| Демпфер силиконовый / DS | `hardware_purchase_quantity_unverified` | — | — | — |
| ШВ Газлифты-А | `hardware_purchase_quantity_unverified` | — | газлифты — 250.0 ₽/шт (ID 274) | — |
| Газлифт лв / GLL | `hardware_purchase_quantity_unverified` | — | — | — |
| Опора | `hardware_purchase_quantity_unverified` | — | металл опора — 5000.0 ₽/шт (ID 495); Регулируемая опора — 50.0 ₽/шт (ID 524) | — |
| Газлифт лв, опора | `hardware_purchase_quantity_unverified` | — | металл опора — 5000.0 ₽/шт (ID 495); Регулируемая опора — 50.0 ₽/шт (ID 524) | — |
| Газлифт лв, вращение | `hardware_purchase_quantity_unverified` | — | — | — |
| Газлифт лв, подъем | `hardware_purchase_quantity_unverified` | — | — | — |
| Газлифт лв, поворот | `hardware_purchase_quantity_unverified` | — | — | — |
| Газлифт пр / GLR | `hardware_purchase_quantity_unverified` | — | — | — |
| Газлифт пр, опора | `hardware_purchase_quantity_unverified` | — | металл опора — 5000.0 ₽/шт (ID 495); Регулируемая опора — 50.0 ₽/шт (ID 524) | — |
| Газлифт пр, вращение | `hardware_purchase_quantity_unverified` | — | — | — |
| Газлифт пр, подъем | `hardware_purchase_quantity_unverified` | — | — | — |
| Газлифт пр, поворот | `hardware_purchase_quantity_unverified` | — | — | — |

## 4. Несовместимые материалы — 21

| Позиция | Причина | Кол-во | Цена-кандидат (прайс) | Прошлые сметы |
|---|---|---|---|---|
| Короб ящика х500 | `drawer_component_candidate` | — | — | — |
| Короб ящика H120 | `drawer_component_candidate` | — | — | — |
| Короб ящика Н120 / KB/120 | `drawer_component_candidate` | — | — | — |
| Короб ящика Н120 | `drawer_component_candidate` | — | — | — |
| Короб ящика Н120 | `drawer_component_candidate` | — | — | — |
| Короб ящика Н120 | `drawer_component_candidate` | — | — | — |
| Профиль1 | `profile_candidate` | — | — | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |
| Панель | `profile_candidate` | — | СТЕНОВАЯ ПАНЕЛЬ ЛДСП EGGER 640*4100*8 — 14440.0 ₽/лист (ID 516); СТЕНОВАЯ ПАНЕЛЬ ЛДСП SLOTEX 600*4200*8 — 9438.0 ₽/лист (ID 517) | — |

## 5. Технологические операции — 5

| Позиция | Причина | Кол-во | Цена-кандидат (прайс) | Прошлые сметы |
|---|---|---|---|---|
| ШН Стенка | `edge_list_unverified` | — | — | — |
| ШВ Стенка | `edge_list_unverified` | — | — | — |
| ШП Стенка корпус | `edge_list_unverified` | — | — | — |
| ШП Стенка корпус | `edge_list_unverified` | — | — | — |
| ШВ Стенка | `edge_list_unverified` | — | — | — |
