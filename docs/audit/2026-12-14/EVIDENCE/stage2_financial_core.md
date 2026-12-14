# Этап 2 — единое финансовое ядро (CORE-03, CORE-04, FIN-01)

**Базовая линия:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Коммит исправления:** `ca7cf57`
**Дата:** 2026-12-14

## 1. Что изменено

| Было | Стало |
|---|---|
| `calculate_full_cost` и `calculate_order` считали финал независимо | оба вызывают один `calculate_cost` |
| `apply_order_totals` перезаписывал поля результата | функция удалена; второго расчёта нет |
| замер исключался из базы прибыли/монтажа в заказе | замер входит в базу один раз, как в политике |
| замер и доставка добавлялись сверху | передаются в `calculate_cost` сразу |
| заказной путь без `risk_reserve`/`min_margin` | `policy.as_cost_kwargs()` целиком |
| налоговая база = `cost_price + delivery_internal` | `subtotal + delivery_internal + техдир + зарплаты` |
| клиентская доставка исключалась из налога | входит в доход (FIN-10) |
| строки КП = `total_base_cash` без скидки | полный P&L: материалы…доставка, скидка/бонус; сумма = `final_cash` |
| Excel-изделие = 4 компонента | все 10 компонентов |
| бонус дизайнера отключал проверку итога | проверка всегда, бонус в формуле |
| вариант КП: скидка умножением после расчёта | `DiscountInfo` внутри `calculate_cost` |

## 2. До / после

Контрольный пример: закупка 100 000 ₽.

| Показатель | До | После |
|---|---:|---:|
| `calculate_full_cost` final | 331 619 | 331 619 |
| `calculate_order` final | 330 006 | **331 619** |
| Δ между путями | **−1 613** | **0** |
| Безнал (order) | 361 756,60 | **363 780,90** |
| Налоговая база | 225 119 | **76 623** |
| УСН 15 % | 33 767,85 | **11 493,45** |
| Чистая прибыль | 191 351,15 | **65 129,55** |

Важно: **60 670 ₽ из аудита не является эталоном** — там не вычтен
техдиректор (4 753 ₽) и исключён доход от клиентской доставки (10 000 ₽).
Корректный результат по утверждённой формуле — **65 129,55 ₽**.

Проверка: `EVIDENCE/stage2_finance_after.txt`.

## 3. Строки КП

Было (скидка 10 % + бонус):

```
Изделия (работа и материалы) 31 945,60
Замер                        2 500,00
Доставка                    10 000,00
ИТОГО                       44 445,60   ≠ final_cash 44 445,11
```

Стало:

```
ЛДСП/ХДФ                     5 600,00
Кромка                         850,00
Фасады                       3 311,60
Фурнитура                      300,00
Изготовление                 8 049,00
Монтаж                       5 409,00
Замер объекта                2 500,00
Проектирование                 805,00
Прочие расходы                 503,00
Прибыль                      8 198,00
Технический директор           533,00
Зарплаты                         0,00
Скидка                      -3 606,00
Бонус дизайнера              3 605,84
Доставка клиенту            10 000,00
ИТОГО                       46 058,44   = final_cash
```

Проверка: `EVIDENCE/stage2_core_after.txt` (`KP rows total == final_cash`,
`DELTA=0.0`).

## 4. Тесты

- `tests/test_financial_core.py` — 10 тестов: единый финал, замер один раз,
  строки КП, налог, внутренняя доставка, доход от доставки, risk/min_margin,
  бонус не отключает проверку, Excel-компоненты.
- `tests/test_order_calc.py`, `tests/test_order_apartment.py` — формулы
  обновлены под единый расчёт.
- `tests/test_calculation_service.py`, `tests/test_tax_policy.py` — инварианты
  обновлены под новую базу налога.
- `tests/test_kp_variants.py` — скидка через расчёт, 90 % блокирует вариант.

Итог: **1071 passed, 1 skipped**; `ruff check app` — чисто.

## 5. Закрытые дефекты

| ID | Статус | Доказательство |
|---|---|---|
| CORE-03 | VERIFIED | `test_order_lines_sum_equals_final_*` |
| CORE-04 | VERIFIED | `test_full_cost_and_order_totals_are_identical` |
| CORE-05 | VERIFIED | `test_order_respects_policy_risk_and_min_margin` |
| FIN-01 | VERIFIED | `test_tax_uses_full_cost_tech_director_and_delivery_income` |
| FIN-02 | VERIFIED | `test_bonus_does_not_disable_final_total_check` |
| FIN-04 | VERIFIED | `test_product_total_includes_all_ten_components` |
| FIN-05 | VERIFIED | `test_high_discount_blocks_variant_below_cost` |
| FIN-06 | FIXED | `.env.example` PROFIT_RATE=0.30 |
| FIN-07 | VERIFIED | `test_internal_delivery_reduces_tax_base` |
| FIN-10 | VERIFIED | `test_delivery_income_is_not_excluded_from_tax_base` |

## 6. Что осталось

- CORE-01/CORE-02 — совместный раскрой и деталировка (этап 3).
- REC-01, полнота спецификации — этап 4.
- FIN-08 (варианты не берут policy из БД), FIN-09 (совместимость фурнитуры) — не входили в этап 2.
- SEC-03 — процедура готова, ротация ждёт решения.

## 7. Воспроизведение

```powershell
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe -m pytest -q tests\test_financial_core.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_finance.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_core.py
```
