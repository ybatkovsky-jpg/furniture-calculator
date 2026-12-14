# Передача спецификации БАЗИС в единое финансовое ядро

Модуль: `app/services/bazis_estimate_bridge.py`,
`estimate_from_procurement(procurement, *, quote_id, job_id, spec,
policy_version, policy_status) -> Estimate`.

Задача пункта: показать частичную закупочную оценку БАЗИС в том же
каноническом виде, что и остальные сметы (`app.domain.estimate`), и не дать
случайно выпустить по ней КП. Нового расчётчика цен мост не содержит.

## Что переносится

| Из `build_procurement` | В `Estimate` |
|---|---|
| `lines[].price_item_id`, `sku` | `EstimateLine.price_item_id`, `sku` |
| `lines[].price_name` / `source` | `EstimateLine.name`; CAD-имя — в `reason` |
| `lines[].quantity`, `unit` | `quantity`, `unit`, `purchase_quantity`, `purchase_unit` |
| `lines[].unit_price_rub` | `unit_price` (`Decimal`, HALF_UP до копейки) |
| `lines[].amount_rub` | `total` — сумма как в закупке, без пересчёта |
| `lines[].price_category` | `kind` / `category` (`ldsp`, `edge`, `hinge`… / `material`, `hardware`, `other`) |
| `lines[].quantity_basis`, `source_refs`, `price_date`, `confirmation_status` | `reason` (провенанс строки) |
| `known_purchase_cost_rub` | `totals.purchase_cost` |
| `price_version` | `price_catalog_version` (снимок прайса, от которого считали) |
| `missing[]` | блокирующие `EstimateIssue` с кодом `procurement_missing_<reason>` |
| `complete=False`, `can_issue_kp=False` | `can_approve=False` (всегда, см. ниже) |

`quote_id` собирается из явного `quote_id` → `job_id` (`bazis:<job_id>`) →
номера/имени проекта в `spec` (`bazis:<номер>`). Переданный `spec` с
замечаниями импорта даёт блокирующее `spec_not_verified`: неполный экспорт
БАЗИС не считается подтверждённым составом.

## Что НЕ переносится

- работы (изготовление, монтаж, проектирование, накладные);
- прибыль и зарплаты (техдир, менеджер, дизайнер);
- налоги (УСН), скидка/наценка, доставка клиенту;
- цена клиенту (`furniture_cash`, `final_cash`, `final_noncash`);
- подтверждённые закупочные количества фурнитуры и reviewed-манифест;
- любая позиция без цены в прайсе — не превращается в строку с нулём.

В итогах эти блоки — явные нули. В `issues` это сказано прямо:
`client_price_not_computed` («работы, прибыль, зарплаты, налоги, скидка и
доставка отсутствуют») и `procurement_incomplete` («это не полная
себестоимость»).

## Почему по смете нельзя выпускать КП

`Estimate.can_approve` = нет блокирующих замечаний и есть хотя бы одна строка.
Мост всегда добавляет блокирующие `procurement_incomplete` и
`client_price_not_computed`, поэтому `can_approve` всегда `False` — даже если
передана утверждённая политика (`policy_status="approved"`). Штатная проверка
`app.services.quote_approval` такой снимок не утвердит, а значит КП из него
не выпускается.

Политика не выдумывается: без `policy_version`/`policy_status` поля сметы
пустые, а в `issues` появляются `policy_version_missing` и
`policy_not_approved`. Пустые строки дают `empty_estimate`; расхождение суммы
строк с `known_purchase_cost_rub` — `procurement_lines_total_mismatch`
(блокирующее); неполная закупочная строка — `procurement_line_invalid` (без
подстановки нулевой цены); незнакомая категория прайса — предупреждение
`procurement_category_unknown` (строка остаётся `other`, цена не меняется).

## Связь с `build_estimate`

`build_estimate` — штатный путь для полного `quote`-снимка, и он остаётся
единственным способом получить смету с ценой клиенту. Для закупочной оценки
он не подходит: его финансовые инварианты требуют `subtotal` = себестоимость
+ работы и `furniture_cash` = себестоимость + работы + прибыль + зарплаты −
скидка. У частичной закупки работ и цены клиента нет, и подставлять их ради
прохождения проверок значило бы выдумать деньги. Поэтому мост собирает
`Estimate` напрямую из тех же dataclass'ов (`Estimate`, `EstimateLine`,
`EstimateTotals`, `EstimateIssue`) и денежных помощников (`money`, `qty`).
Формул цены в мосте нет: `total` берётся из `amount_rub`, `unit_price` — из
`unit_price_rub`, `purchase_cost` — из `known_purchase_cost_rub`.

## Ограничения

- Это частичная закупочная оценка, а не полная себестоимость и не цена
  клиенту. Так и надо показывать её менеджеру.
- Количество строк — только подтверждённое прайсом или геометрией БАЗИС:
  площадь панели, измеренная длина кромки, геометрический раскрой листа,
  подтверждённое закупочное количество фурнитуры. Количество фурнитуры по
  объектам CAD не выводится.
- `quantity` хранится с тремя знаками (каноническое `qty`), `total` — сумма
  закупки. Если `quantity × unit_price` расходится с суммой больше 5 копеек,
  ставится предупреждение `procurement_line_rounding`; сумма строки при этом
  не правится.
- Отдельной расчётной единицы в закупочной оценке нет: `unit` и
  `purchase_unit` — единица прайса (лист, м², м, шт).
- `price_catalog_version` — хэш каталога, по которому считали; живую БД мост
  не читает.

## Пример

```python
from app.services.bazis_estimate_bridge import estimate_from_procurement
from app.services.bazis_procurement import build_procurement

procurement = build_procurement(spec, items, matches)
estimate = estimate_from_procurement(
    procurement,
    job_id="job-1",
    spec=spec,
    policy_version="",       # политика не передана => пустые поля + issues
    policy_status="",
)
assert not estimate.can_approve
```

## Что осталось для полной передачи

1. Подтверждённые технологом количества (фурнитура, кромка, крепёж) и
   reviewed-манифест — без них `missing` остаётся, а `procurement_incomplete`
   не снимается.
2. Зафиксированный снимок прайса и подтверждённые позиции без цены (счёт
   поставщика) — сейчас каждая такая позиция блокирует смету.
3. Расчёт работ, прибыли, налогов и доставки по утверждённой политике — это
   отдельный полный `quote`-снимок и `build_estimate`, а не мост.
4. Сверка `known_purchase_cost_rub` с принятой закупочной себестоимостью
   (накладная/счёт) — мост переносит цифру, но не доказывает её.
5. Проверка на реальном 600 мм кандидате после подтверждения состава
   технологом; в Git — только обезличенный отчёт и тесты.
