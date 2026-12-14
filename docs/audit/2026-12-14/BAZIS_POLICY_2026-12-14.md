# Финансовая политика 1.0 в calc_settings и единое финансовое ядро

**Дата:** 2026-12-14 · **Ветка:** `integration/bazis-order-pipeline`
**Рабочая БД и утверждённая политика не изменялись.**

## 1. Заполнение calc_settings на копии БД

Скрипт: `scripts/bazis_policy_prepare.py`.
Копия: `temp/kitchen/price_backfilled_policy1.db` (копия рабочей БД с
восстановленными характеристиками).

В `calc_settings` вставлена одна активная запись политики 1.0:

- прибыль — 0,30;
- монтаж — 0,15;
- безнал — 1,10;
- изготовление — 0,80, проектирование — 0,10, накладные — 0,05,
  техдир — 0,015, менеджер/дизайнер — 0;
- замер — 2 500, доставка внутренняя — 6 500, клиенту — 10 000;
- `is_active=1`, `is_default=1`.

Проверено загрузчиком `load_policy_from_sqlite`: `source="db"`,
`version="1.0"`, `policy_status="approved"`,
`profit_rate=0.30`, `installation_rate=0.15`,
`noncash_markup=1.10`, `compliance_issues=[]`.
Отчёт: `BAZIS_POLICY_COPY_2026-12-14.json`.

Рабочая БД осталась с `calc_settings rows=0`; политика в ней не менялась.

## 2. Производственный режим без активной политики

В `tier_estimate` добавлена проверка: если `settings.is_production` и
политика загружена не из БД (`source != "db"`), добавляется блокирующее
замечание «В производственном режиме нет активной политики в БД:
утверждение КП запрещено», `policy.status="unverified"`,
`client_price.available=false`, `estimate.can_approve=false`.

Тесты: `tests/test_bazis_policy_prepare.py`
(3 теста: заполнение копии, отказ без политики в prod, чтение политики
из подготовленной копии в prod).

## 3. Три комплектации через единое финансовое ядро

Прогон `scripts/bazis_kitchen_demo.py` на копии с политикой 1.0:

| Комплектация | Политика | Известная закупка | Итог (диагностика) | Цена клиенту |
|---|---|---:|---:|---|
| Стандарт | db / 1.0 / approved | 25 435,88 | 94 873,88 | blocked |
| Премиум | db / 1.0 / approved | 30 221,66 | 110 067,66 | blocked |
| VIP | db / 1.0 / approved | 34 568,00 | 123 867,00 | blocked |

Все три считаются через `calculate_order` (доставка один раз за рейс,
общий раскрой, 30 %/15 %/×1,10). `client_price.available=false`:
закупка неполная/есть допущения, поэтому сумма доступна только как
диагностическая, не как цена клиенту.

## 4. Воспроизведение

```powershell
python scripts/bazis_policy_prepare.py `
  --source-db temp/kitchen/price_backfilled.db `
  --target-db temp/kitchen/price_backfilled_policy1.db `
  --report docs/audit/2026-12-14/BAZIS_POLICY_COPY_2026-12-14.json

python scripts/bazis_kitchen_demo.py `
  --tree temp/kitchen/tree_elements.json `
  --database temp/kitchen/price_backfilled_policy1.db
```
