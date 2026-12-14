# Независимая проверка HEAD 469279d — исправления (turn 5)

**База проверки:** `469279d` (после публикации STO-01…05).
**Итоговый HEAD:** см. `git rev-parse origin/reconstruction-engine-plan`.
**Тесты:** 1106 passed, 1 skipped; `ruff check app` — чисто.

---

## 1. Воспроизведённые дефекты и исправления

| ID | Что воспроизведено | Исправление | Тест |
|---|---|---|---|
| CORE-01 | смешанный заказ: изделие с деталировкой + изделие только с предварительной стоимостью — материал второго терялся | `calculate_order`: совместный раскрой + `material_cost` изделий без деталировки | `test_mixed_order_keeps_preliminary_product_cost` |
| CORE-02 | разные ЛДСП (артикул/декор/толщина/формат) сливались в одну группу | ключ `joint_nesting`: `material_id + decor + thickness + sheet_format` | `test_different_materials_are_not_merged_by_ldsp_name` |
| REC-01 | `unplaced` совместного раскроя не блокировал КП; `below_cost` заказа не блокировал | `OrderTotals.blocking_reasons`: unplaced + below_cost | `test_joint_unplaced_blocks_kp`, `test_below_cost_blocks_order_kp` |
| SEC-01 | два менеджера могли одновременно создать/перезаписать заказ | `save_order(require_owner=...)` внутри транзакции; `OrderOwnershipError` | `test_concurrent_create_only_one_owner_wins` |
| STO-02 | изменение существующего заказа без версии | `MissingExpectedVersionError`; Web → 428 | `test_missing_expected_version_rejected` |
| STO-01 | утверждался текущий расчёт с произвольным номером версии | `load_version`; `/approve` требует `version`; 404 на несуществующую | `test_approve_old_version_and_excel_use_saved_snapshot` |
| CORE-03 | Excel заказа пересчитывался после утверждения | Excel/KP из `approval["totals"]` | тот же тест + `fake_write` |
| FIN-08 | Web/КП считали политику из config, а не из БД | `load_default_policy_sync`; передаётся в анализ, заказ, варианты, утверждение | `test_sync_policy_reads_calc_settings`, `test_web_order_uses_db_policy`, `test_build_variants_uses_passed_policy` |
| FIN-09 | совместимость петель/ящиков не проверялась | `check_modules`: петли по высоте/бренду, ящики по паспортной ширине/нагрузке | `test_drawer_width_over_series_blocks`, `test_insufficient_hinges_blocks` |
| BAZ-06 | +4 мм в размере детали, двойной учёт пропила | `finished_*`/`cutting_*`/`allowance_mm=0`/`kerf_mm`; `+4` убран из parts/bom/quantity | `tests/test_baz06_sizes.py` |

## 2. До / после

| Показатель | До | После |
|---|---:|---:|
| Дно модуля 600 | 604×564 | **600×560** |
| Боковина 600×560×820 | 564×824 | **560×820** |
| Припуск | +4 мм неявно | **0, явное поле** |
| Площадь 600×560 | 1,95144 м² | **1,9264 м²** |
| Кромка golden | 737,5 | **720,0** |
| Себестоимость golden | 28 521,5 | **28 504,0** |
| КП golden (кухня) | 192 753 | **192 683** |
| Смешанный заказ | материал второго изделия терялся | **сохранён** |
| Два менеджера, новый заказ | возможна перезапись | **1 победитель, 9 отказов** |

## 3. Коммиты

- `9300eb9` — CORE-01/02/03, REC-01, SEC-01, STO-01/02.
- `b7d593b` — возврат этих дефектов в `IN_PROGRESS` по итогам проверки.
- `b24a770` — FIN-08, FIN-09, BAZ-06 + тесты.
- `6fa10a3` — статусы VERIFIED.

## 4. Осталось

- SEC-03: ключ не отозван, история не переписана (нет разрешения).
- 34 OPEN: BAZIS job-контракт/сверловка/пути, REC-02/04, ARC, TST и др.
- `allowance_mm` для станка должен задать технолог; по умолчанию 0.
