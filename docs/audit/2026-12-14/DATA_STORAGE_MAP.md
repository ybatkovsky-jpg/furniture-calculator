# Карта данных и хранилищ

**Дата:** 2026-12-14 · **HEAD:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Метод:** чтение кода + `PRAGMA`/`alembic` на рабочей БД (без изменений), эксперименты на копиях (`EVIDENCE/storage_logs.txt`).

---

## 1. Сводная карта

| Хранилище | Путь | Кто пишет | Схема | Миграции | Статус |
|---|---|---|---|---|---|
| Основная SQLite | `data/furniture.db` | SQLAlchemy (`app/db/session.py`), `order_store`, `web_quote_store`, скрипты | 17 таблиц | Alembic (не все) | рабочее |
| Заказы (ad-hoc) | те же `orders`, `order_versions`, `order_approvals` | `app/services/order_store.py` (sqlite3) | `CREATE TABLE IF NOT EXISTS` в коде | **нет** | риск |
| Веб-расчёты | `web_quotes`, `web_quote_versions` | SQLAlchemy | Alembic `e7a1c3d5f9b2`, `d4e6f8a0b2c3` | есть | рабочее |
| Прайс | `price_items`, `price_history`, `price_matches` | `price_manager`, импорт xlsx | Alembic baseline + `0584…`, `c8f1…` | есть | рабочее |
| Проекты | `projects`, `project_statuses` | `ProjectImportService`, `project_status_store` | Alembic baseline + `f5a2…` | есть | рабочее |
| Расчёты | `calculations`, `calculation_versions`, `glass_types`, `calc_settings`, `commercial_offers` | бот/SQLAlchemy | Alembic | есть | рабочее |
| JSON заказов | `data/orders.json` (3 заказа, 19 КБ) | старый `orders.json` | — | импортируется `migrate_json()` и **переименовывается** | риск |
| Кэш распознавания | `data/recognition_cache/*.json` (38 файлов) | `recognition_cache.save()` | JSON | — | рабочее |
| Проекты-файлы | `data/projects/<id>/project.json` + source | `ProjectImportService` | JSON | — | рабочее |
| Бэкапы | `backups/furniture_20261212_201027.db` (901 КБ) | `scripts/backup_db.py` | SQLite | — | одноразовый |
| Артефакты | `temp/`, `output/`, `pdfs/`, `KP/`, `проекты дизайнера/` | прогоны | файлы | — | вне Git |
| PostgreSQL | `docker-compose.postgres.yml`, `asyncpg`, `psycopg` | заявлен | — | — | **не используется заказами** |

---

## 2. SQLite: фактическое состояние

`python _audit_work/2026-12-14/inspect_db.py`:

```
TABLES: alembic_version, calc_settings, calculation_versions, calculations,
        commercial_offers, glass_types, order_approvals, order_versions, orders,
        price_history, price_items, price_matches, project_statuses, projects,
        sqlite_sequence, web_quote_versions, web_quotes
calculations: 18      orders: 4           order_versions: 39
order_approvals: 4    price_items: 532    price_history: 180
projects: 53          web_quotes: 5       web_quote_versions: 20
integrity_check: ok   journal_mode: wal   foreign_keys: 0 (прямое соединение)
```

Примечание: `PRAGMA foreign_keys=0` выше — свойство прямого соединения `sqlite3` в диагностическом скрипте. SQLAlchemy-движок включает FK через listener (`app/db/session.py:27-39`: WAL, synchronous=NORMAL, busy_timeout=5000, foreign_keys=ON), `order_store._connect` — тоже (`foreign_keys=ON`).

### 2.1. Таблицы, создаваемые вне Alembic

`app/services/order_store.py:36-60` на **каждом** соединении:

```sql
CREATE TABLE IF NOT EXISTS orders (...);
CREATE TABLE IF NOT EXISTS order_approvals (...);
CREATE TABLE IF NOT EXISTS order_versions (...);
```

Alembic создаёт 7 базовых таблиц + `project_statuses`, `calculation_versions`, `web_quotes`, `web_quote_versions`, `price_matches`, но **не** `orders/order_versions/order_approvals`.

Последствия:

- схема заказов не версионируется и не откатывается;
- при удалении БД таблицы появятся только после первого `save_order`;
- `ALTER TABLE orders ADD COLUMN owner` выполняется вручную в коде (строка 43-45), а не миграцией.

### 2.2. Alembic

- 12 миграций, линейная цепочка.
- Голова: `c8f1e3a5b7d2` (`price_matches`).
- `alembic current` = head.
- Порядок: `<base> → 0584ae647f77 → d9f83e7e2906 → 123c453dd1ed → f5a2c9d1e8b7 → b7e1c4a9d2f3 → c9d3e5f7a1b2 → e7a1c3d5f9b2 → b2c4d6e8f0a1 → d4e6f8a0b2c3 → f6a8b0c2d4e6 → a8c1e3f5b7d9 → b9d2f4a6c8e0 → c8f1e3a5b7d2`.

Замечание: `docs` и `AGENTS.md` называют головой `f6a8b0c2d4e6` и 10 миграций — устарело.

---

## 3. Прямой `sqlite3` в обход SQLAlchemy

33 вызова `sqlite3.connect` в `app/` и `scripts/` (`EVIDENCE/diag_scan.txt`):

| Файл | Назначение | Режим |
|---|---|---|
| `order_store.py` | заказы/версии/approvals/бэкап | запись |
| `web/server.py:275,586,662,1393` | каталог, прайс, проекты | read-only |
| `kp_variants.py:145` | каталог материалов | read-only |
| `price_book.py:115,189` | цены | read-only |
| `price_match_store.py:14` | соответствия | запись |
| `scripts/*` | аудит/импорт/бэкап | разное |

Риск не в самом `sqlite3`, а в том, что **своя БД** выбирается по своему пути, а не по `DATABASE_URL`.

### 3.1. Проверка `DATABASE_URL`

```
sqlite+aiosqlite:///./data/furniture.db  -> data\furniture.db
sqlite+aiosqlite:///D:/tmp/custom.db     -> D:\tmp\custom.db
postgresql+psycopg://…                   -> data\furniture.db   ← fallback
```

`order_store.db_path()` при не-sqlite URL возвращает `data/furniture.db`. Значит, при переходе на PostgreSQL заказы останутся в локальном SQLite, а расчёты/прайс уедут в Postgres. Это **раздвоение данных**, а не «поддержка PostgreSQL».

---

## 4. Версии и утверждения

### 4.1. Как хранятся

- `order_versions`: `(order_id, version_no, snapshot, reason, created_at)`, `UNIQUE(order_id, version_no)`.
- `order_approvals`: `(order_id, version_no, snapshot, approved_by, created_at)`, `UNIQUE(order_id, version_no)`.
- `web_quote_versions`: аналогично для веб-расчётов.

### 4.2. Что проверено

- Версии растут 1, 2, 3… (тест `test_order_store_versions`).
- Утверждённый КП не перезаписывается: `approve_order` возвращает существующий snapshot (`order_store.py:207-212`).
- После изменения заказа `GET /api/orders/{id}/kp` возвращает старый утверждённый КП (`frozen=true`) — это подтверждено экспериментом `W3` (`EVIDENCE/web_logs.txt`).
- Но нового утверждения для новой версии в UI нет; API `approve` есть, страница — нет.

### 4.3. Что теряется

- `migrate_json` переносит только `products/totals/price_version/policy_version/meta`; `versions` и `owner` игнорируются.
- Эксперимент: JSON с 3 версиями и owner `manager-A` → в БД 1 версия и owner `local`; исходный `orders.json` переименован в `.migrated`.
- `save_order` при обновлении пишет `owner` из аргумента (по умолчанию `local`), поэтому сохранение без owner стирает авторство.

---

## 5. Транзакции и конкурентность

- `order_store._connect`: `timeout=10`, `PRAGMA busy_timeout=5000`, `foreign_keys=ON`.
- SQLAlchemy: listener на `connect` включает `foreign_keys=ON`, `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000` (`app/db/session.py:27-39`). Это корректно.
- Запись — `with conn:` (одна транзакция на save).
- Номер версии: `SELECT COALESCE(MAX(version_no),0)+1` **до** вставки, без блокировки.
- Эксперимент: 10 потоков сохраняют один заказ → 3 `IntegrityError: UNIQUE constraint failed: order_versions.version_no`, в БД 7 версий из 10 (`EVIDENCE/concurrency_logs.txt`).

---

## 6. Резервное копирование и восстановление

- `order_store.backup_database()` — `sqlite3.backup()` в `data/backups/furniture-YYYYmmdd-HHMMSS.db`.
- `scripts/backup_db.py` — read-only источник, проверка `integrity_check`, запись в `backups/`.
- Фактически есть один бэкап `backups/furniture_20261212_201027.db` (901 КБ).
- Восстановление проверено ранее по журналу AGENTS (17.11), но **автоматического теста восстановления нет**.
- Бэкапы не шифруются и лежат рядом с БД.

---

## 7. PostgreSQL: нужен ли

Факты:

- 4 заказа, 18 расчётов, 53 проекта, 1 менеджер (локальный режим).
- Конкурентная запись уже теряет данные на SQLite — проблема не в технологии, а в отсутствии блокировки/sequence.
- PostgreSQL-композа и драйверы есть, но заказы в него не пишутся; миграции совместимы не полностью (используется `sqlite`-специфичный `sqlite_sequence`, ad-hoc DDL).

Вывод: **миграция на PostgreSQL сейчас не обоснована**. Сначала:

1. починить конкурентность (BEGIN IMMEDIATE / sequence / retry);
2. перевести `order_store` на SQLAlchemy;
3. добавить все таблицы в Alembic;
4. и только при реальной многопользовательской нагрузке — PostgreSQL как смена драйвера, без переписывания моделей.

---

## 8. Риски и рекомендации

| Риск | Приоритет | Действие |
|---|---|---|
| `orders*` вне Alembic | P1 | миграция + убрать DDL из `_connect` |
| `DATABASE_URL=postgres` → SQLite | P1 | запретить fallback, перевести на SQLAlchemy |
| Потеря версий/owner при импорте JSON | P0 | импорт с версиями, backup исходника |
| Конкурентная запись | P0 | `BEGIN IMMEDIATE`/sequence/retry |
| Бэкапы без шифрования | P1 | шифрование + политика хранения |
| `orders.json` будет переименован при старте | P1 | сначала backup, импорт по флагу |
| Дубли `price_history` при импорте | P2 | идемпотентность по hash строки |

**Оценка хранения: 5/10.** Данные целы (`integrity_check=ok`), но схема заказов вне миграций, конкурентность теряет записи, а PostgreSQL-путь фиктивен.
