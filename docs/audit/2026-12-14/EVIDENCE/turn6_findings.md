# Дополнительные замечания HEAD 28f448b — исправления

**Тесты:** 1121 passed, 1 skipped; `ruff check app` — чисто.

---

## 1. Двойной учёт в смешанном заказе

Было: изделие с деталями, но без полного набора цен, попадало в `joint_nesting`
(его детали учитывались в `joint_cost`) **и** его `material_cost` добавлялся
сверху.

Стало: `joint_nesting` строится только по `joint_products` (есть детали **и**
цены листа). Изделие без цен идёт только по своей предварительной стоимости.

Тест: `test_mixed_product_with_parts_but_no_prices_is_not_double_counted` —
1 деталь в раскрое, материал = 5 000 + 1 000 = 6 000, а не 11 000.

## 2. Неизвестная глубина

`quantity_calc` по-прежнему даёт предварительную оценку с типовой глубиной и
warning. `calculate_full_cost` теперь ставит `can_issue_kp=False` с причиной
«Глубина модуля не подтверждена: предварительная оценка, утверждение КП
запрещено».

Тест: `test_missing_depth_blocks_kp_but_not_preliminary_estimate`.

## 3. Расчётное количество петель ≠ подтверждённое

`calc_engine` больше не передаёт `quantities.hinges_count` как
`hinge_count`. Проверка совместимости выполняется только по явному
`hinge_count` конкретного модуля (или единственного модуля заказа). Если его
нет — `hinge_count_unconfirmed` / `needs_confirmation`.

Тест: `test_calculated_hinge_count_is_not_confirmed`.

## 4. Совместимость по модулю и артикулу

`check_modules` берёт `module["hardware"]`, `module["hinge_count"]`,
`module["drawer_article"]`, `module["drawer_system"]`. Глобальный
`hardware["hinge_count"]` применяется только к единственному модулю заказа.
Для ящиков — серия/паспорт конкретного модуля.

Тесты: `test_compatibility_is_per_module_not_order_total`,
`test_drawer_compatibility_uses_module_series`.

## 5. Паспортные данные → подтверждение технолога

Если у системы ящиков нет `max_width_mm`/`max_load_kg` или у петель нет
подтверждённого количества — issue `needs_confirmation`
(`drawer_series_data_missing`, `hinge_count_unconfirmed`), а не молчаливое
«ок». Это видно в `completeness.issues`.

Тест: `test_drawer_series_without_passport_is_not_silent`,
`test_calculated_hinge_count_is_not_confirmed`.

## 6. Недоступная БД не подменяет политику

`load_default_policy_sync` при ошибке БД больше не возвращает
`PricingPolicy.from_config()`, а выбрасывает `PolicyUnavailableError`;
Web отдаёт **503**. У политики появился `source` (`config`/`db`) для
диагностики.

Тесты: `test_policy_loader_raises_when_db_unavailable`,
`test_web_order_does_not_fallback_to_config`.

## 7. Конфликт цены/формата артикула

`calculate_order` и `product_from_result` больше не используют «первое
значение». При разных ценах/форматах одного ключа добавляется
`Конфликт ...`, `can_issue_kp=False`.

Тесты: `test_material_price_conflict_blocks`,
`test_product_price_conflict_is_explicit_not_first_wins`.

## 8. Файлы

- `app/services/order_calc.py` — mixed/joint/conflicts.
- `app/services/calc_engine.py` — unknown depth, no calculated hinge count.
- `app/services/completeness.py`, `compatibility.py` — per-module/passport.
- `app/services/pricing_policy.py`, `app/web/server.py` — fail-closed policy.
- `tests/test_core_mixed_materials.py`, `test_dimension_validation.py`,
  `test_fin08_fin09.py`, `test_policy_unavailable.py`.
