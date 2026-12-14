# TST-03 — изоляция тестовой БД

**Статус:** FIXED / VERIFIED
**Коммит исправления:** `e255ec9`
**Базовая линия:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`

## До

`tests/test_order_web.py` вызывает `save_order` через приложение, а
`order_store.db_path()` читает `settings.database_url` из `.env`:
`sqlite+aiosqlite:///./data/furniture.db`. Фикстура `price_database`
патчила только `server.DB_PATH`/`kp_variants.DB_PATH`, не трогая
`settings.database_url`.

Следствие: в `data/furniture.db` появлялись тестовые заказы
`itg-order-1`, `iso-A`, `iso-B`, `itg-frozen-1`, а прогон тестов менял
mtime рабочей БД.

## Исправление

`tests/conftest.py`:

- создаёт сессионный временный каталог `furniture-calc-tests-*`;
- делает согласованную копию рабочей БД через `sqlite3.backup()`;
- **до первого импорта `app.*`** выставляет `DATABASE_URL` на копию и
  `PROJECTS_DIR` во временный каталог;
- autouse-фикстура переводит `server.DB_PATH`, `kp_variants.DB_PATH`,
  `price_match_store.DB_PATH` на копию.

`tests/test_db_isolation.py` — 3 регрессионных теста:

1. `settings.database_url` содержит временный каталог;
2. модульные `DB_PATH` указывают на копию;
3. `save_order` не меняет mtime `data/furniture.db`.

## После

```
python -m pytest -q
1054 passed, 1 skipped, 2 warnings in 56.43s
```

Проверка mtime:

```
production mtime before=639328133785742358
production mtime after =639328133785742358
changed=False
```

До исправления тот же прогон давал `1051 passed` и менял БД.

## Воспроизведение

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_db_isolation.py tests\test_order_web.py
```

Ожидание: 6 passed, mtime рабочей БД не меняется.
