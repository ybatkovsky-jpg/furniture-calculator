# Базовая линия аудита — 2026-12-14

**SHA:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Ветка:** `fix/audit-2026-12-14` (создана от `reconstruction-engine-plan`; сам SHA не менялся)
**Дата фиксации:** 2026-12-14

Базовая линия зафиксирована по распоряжению собственника. Все исправления
сравниваются с этим состоянием.

---

## 1. Состояние репозитория

| Показатель | Значение |
|---|---:|
| Ветка аудита | `reconstruction-engine-plan` |
| HEAD | `43a98dfe9cd46cb62f575af9870e2612cc80764b` |
| Коммитов в ветке | 346 |
| Опережение `commit-changes` | +180 |
| Отслеживаемых файлов | 650 |
| Python-файлов | 395 |
| Строк Python | 58 663 |
| Модулей `app/` | 128 |
| Тестовых файлов | 136 |

## 2. База данных

`integrity_check = ok`, `journal_mode = wal`.

| Таблица | Строк |
|---|---:|
| `calculations` | 18 |
| `orders` | 4 (только тестовые `itg-*`, `iso-*`) |
| `order_versions` | 39 |
| `order_approvals` | 4 |
| `price_items` | 532 (активных 311) |
| `price_history` | 180 |
| `projects` | 53 |
| `web_quotes` | 5 |

Alembic: 12 миграций, одна голова `c8f1e3a5b7d2`, `current = head`.

## 3. Тесты

```
python -m pytest -q
1051 passed, 1 skipped, 2 warnings in 72.54s
```

```
python -m pytest -q --cov=app --cov-report=term:skip-covered
TOTAL  13767 statements  4129 missed  70%
1051 passed, 1 skipped in 119.15s
```

`ruff check app` — чисто. `scripts/check_phases.py` — 59/59.

## 4. Резервные копии

Каталог: `backups/audit_2026-12-14/` (вне Git).

- `furniture.db` — согласованная копия через `sqlite3.backup`;
- `historical_catalog.db`;
- `data__orders.json`;
- `.env`, `.env.example`, `app__config.py`, `alembic.ini`;
- `price_items.csv`, `price_history.csv`;
- `MANIFEST.json` — SHA-256 каждого файла.

Команда воспроизведения:

```powershell
.\.venv\Scripts\python.exe scripts\audit\snapshot_state.py
```

## 5. Контрольный реестр дефектов

- `DEFECT_REGISTER.csv` — 60 дефектов, доказательная база аудита (не переписывается).
- `DEFECT_STATUS.csv` — контрольный реестр статусов `OPEN / IN_PROGRESS / FIXED / VERIFIED`.

Команды:

```powershell
.\.venv\Scripts\python.exe scripts\audit\defect_status.py init
.\.venv\Scripts\python.exe scripts\audit\defect_status.py set SEC-01 FIXED --commit <sha> --note "..."
.\.venv\Scripts\python.exe scripts\audit\defect_status.py set SEC-01 VERIFIED --note "pytest ..."
.\.venv\Scripts\python.exe scripts\audit\defect_status.py report
```

Исходно все 60 дефектов — `OPEN`.

## 6. Воспроизводимость диагностики

Скрипты аудита лежат в `docs/audit/2026-12-14/EVIDENCE/scripts/` и в
`_audit_work/2026-12-14/` (рабочий каталог, в Git не входит).

Команды воспроизведения — `docs/audit/2026-12-14/EVIDENCE/README.md`.
Результат проверки — `docs/audit/2026-12-14/REPRODUCIBILITY.md`.

## 7. Известное ограничение базовой линии

`TST-03`: `tests/test_order_web.py` пишет в рабочую `data/furniture.db`,
потому что изоляция БД в `tests/conftest.py` покрывала прайс, но не
`settings.database_url` для `order_store`. В базе на момент фиксации —
только тестовые заказы `itg-order-1`, `iso-A`, `iso-B`, `itg-frozen-1`.
Дефект исправляется на этапе 0.
