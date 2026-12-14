# STO-01…STO-05 — хранение заказов и доступ к веб-расчётам

**Базовая линия:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Дата:** 2026-12-14
**Коммит:** см. `DEFECT_STATUS.csv` (после push).

---

## 1. STO-01 — полная история заказов

`migrate_json` переписан:

- сохраняет **все** версии из `orders.json` (`version`, `created_at`, `reason`,
  `products`, `totals`, `price_version`, `policy_version`);
- сохраняет `owner` (в файле его не было — ставится `local`, при наличии
  берётся из JSON);
- импортирует `approvals`, если они есть;
- **не переименовывает и не удаляет** исходный `orders.json`;
- идемпотентен: повторный запуск не создаёт дублей версий.

Проверка на реальном `data/orders.json` (без вывода содержимого):

```
imported 3
orders 3
versions [2, 2, 2]
source exists True
```

Было: `3 версии -> 1`, `owner manager-A -> local`, исходник переименовывался.

## 2. STO-02 — конкурентная запись

`save_order`:

- повтор при `IntegrityError`/`OperationalError` (до 6 попыток);
- `expected_version` — оптимистичная блокировка: несовпадение версии
  выбрасывает `OrderConflictError`, веб возвращает **409** с текущей версией;
- владелец не сбрасывается на `local` при сохранении без явного owner.

Проверка:

```
10 потоков -> 0 ошибок, 10 версий (1..10)
```

Было: 3 из 10 — `UNIQUE constraint failed`, 7 версий.

## 3. STO-03 — SQLAlchemy и Alembic

- `app/models/order.py`: `Order`, `OrderVersion`, `OrderApproval`.
- `app/services/order_store.py` — SQLAlchemy `Session`, без `CREATE TABLE`.
- Миграция `d1f2a3b4c5d6`:
  - создаёт таблицы на пустой БД;
  - на существующей — добавляет недостающие колонки/индексы;
  - `orders.owner`, `ix_orders_owner`, `ix_orders_updated_at`,
    `ix_order_versions_order`, `ix_order_approvals_order`.
- Проверка на копии рабочей БД и на пустой БД: `alembic upgrade head` →
  `d1f2a3b4c5d6`, все три таблицы и индексы на месте.
- Рабочая БД переведена на `e2a3b4c5d6e7`; `orders=4`, `versions=39`,
  `integrity_check=ok` (данные не потеряны).

## 4. STO-04 — единый DATABASE_URL

- `order_store` берёт URL из `settings.database_url`, синхронный драйвер —
  через `app.db.urls.sync_database_url` (`sqlite+aiosqlite` → `sqlite`,
  `postgresql+asyncpg` → `postgresql+psycopg`).
- Для PostgreSQL `db_path()` возвращает `None`; SQLite-файл не создаётся.
- `backup_database()` для PostgreSQL возвращает `None` (файловый backup
  SQLite неприменим).
- Тест: `order_store._engine()` при `postgresql+asyncpg://…` имеет драйвер
  `postgresql+psycopg`.

Было: при `DATABASE_URL=postgres…` заказы писались в `data/furniture.db`.

## 5. STO-05 — доступ к web_quotes

- Миграция `e2a3b4c5d6e7`: `web_quotes.owner` + индекс.
- `save_web_quote`/`load_web_quote` сохраняют и возвращают owner.
- При создании расчёта owner = identity менеджера.
- Все маршруты расчёта проверяют владельца:
  `versions`, `approval`, `approve`, `excel`, `kp`, `kp-pdf`, `recalc`,
  `confirmation`.
- Чужой расчёт → **403**; без аутентификации → **401**.
- Старые снимки без owner в dev разрешены, в prod запрещены.

Тесты: `tests/test_web_quote_owner.py` (3), `tests/test_web_quote_store_owner.py` (1).

## 6. Тесты

```
1090 passed, 1 skipped
```

`ruff check app` — чисто.

## 7. Закрытые дефекты

| ID | Статус | Доказательство |
|---|---|---|
| STO-01 | VERIFIED | 3 заказа / 2 версии каждый; owner сохранён; исходник цел |
| STO-02 | VERIFIED | 10 потоков → 10 версий, 0 ошибок; 409 при expected_version |
| STO-03 | VERIFIED | Alembic `d1f2a3b4c5d6`, модели, тест миграций |
| STO-04 | VERIFIED | sync-драйвер PostgreSQL, `db_path=None`, нет SQLite fallback |
| STO-05 | VERIFIED | owner в web_quotes, 403 чужому, 401 без сессии |

## 8. Осталось

- STO-05: старые `web_quotes` без owner в prod блокируются — нужен скрипт
  назначения владельца при миграции клиентских данных.
- BAZ-06: анализ +4 мм (документ, без изменения правил).
- BAZ-01/02/07/08/09 — зона `fix/bazis-reliability` / следующий пакет.
