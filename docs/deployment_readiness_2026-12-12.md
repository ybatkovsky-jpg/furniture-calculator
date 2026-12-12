# Развёртывание, проверка и откат — 2026-12-12

Документ для приёмки ветки `reconstruction-engine-plan`. Все команды — из корня
репозитория, Windows/PowerShell, Python 3.12.

## 1. Что проверено

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing
.\.venv\Scripts\python.exe -m ruff check app
.\.venv\Scripts\python.exe scripts\check_phases.py
.\.venv\Scripts\python.exe -c "import app.main"
```

Ожидаемый результат на коммите ветки: тесты — зелёные (см. PROGRESS.md,
раздел «Сделано»), `ruff check app` — чисто, `check_phases` — 59/59 (скрипт не
менялся), импорт приложения — без ошибок. Числа берутся из фактического
прогона, а не из этого текста.

## 2. Конфигурация

Обязательные переменные (значения — только в `.env`, не в Git):

| Переменная | Назначение | Fail-closed |
|---|---|---|
| `ENV=prod` | production-режим | без `ADMIN_TELEGRAM_IDS` и `ALLOWED_TELEGRAM_IDS`/`ALLOW_ANY_USER` старт падает |
| `ADMIN_TELEGRAM_IDS` | админы прайса | пусто = админов нет |
| `ALLOWED_TELEGRAM_IDS` | allowlist бота | в prod пусто без `ALLOW_ANY_USER=true` — ошибка |
| `WEB_MANAGER_TOKEN` | доступ к `/api/*` | в prod пусто — веб не стартует, API отвечает 503 |
| `POLICY_VERSION` | версия финансовой политики | неизвестная версия/подмена коэффициентов блокируют КП |
| `DATABASE_URL` | БД | пароль в логи не попадает |
| `VISION_PROVIDER`, `DEEPSEEK_API_KEY` | распознавание | без ключа облачный контур не работает |

Ограничения, введённые в этой ветке:

* `WEB_RECOGNITION_RATE_LIMIT` (по умолчанию 20/мин на клиента);
* `WEB_QUOTES_CACHE_LIMIT` (по умолчанию 200 снимков в памяти);
* `IMPORT_MAX_IMAGE_MB` (20) и `IMPORT_MAX_PDF_MB` (50) — применяются на
  HTTP-слое (413);
* PDF больше 100 страниц отклоняется.

## 3. Подготовка БД

```powershell
# резервная копия с проверкой integrity_check
.\.venv\Scripts\python.exe scripts\backup_db.py --keep 14

# миграции до головы
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

Ожидается одна голова `a8c1e3f5b7d9`. Восстановление проверено тестами
`tests/test_backup_restore.py` и скриптом:

```powershell
.\.venv\Scripts\python.exe scripts\restore_db.py --backup ..\backups\furniture-calculator\<файл>.db --db data\furniture.db --force
```

Скрипт проверяет `integrity_check` копии, сверяет число строк по таблицам и
сохраняет текущую БД как `furniture.db.before-restore-<время>`.

## 4. Запуск

```powershell
# бот
.\.venv\Scripts\python.exe -m app.main

# веб (только локально; в prod обязателен WEB_MANAGER_TOKEN)
.\.venv\Scripts\python.exe scripts\run_web.py
```

Проверка живости веба: `GET http://127.0.0.1:8000/healthz` → `{"status":"ok","database":true}`.

Docker: `docker compose up -d --build`. Образ собирается по allowlist
(`app/`, `alembic/`, `prompts/`, `templates/`, `assets/`), клиентские папки в
контекст не попадают. У бота нет HTTP-эндпоинта, поэтому `HEALTHCHECK` —
smoke-проверка импорта, а не проверка живости процесса.

## 5. Приёмка изменений

1. `pytest -q` — зелёный; приложить лог.
2. `ruff check app` — чисто.
3. `scripts/benchmark_readiness.py` — отчёт `docs/benchmark_readiness_2026-12-12.md`;
   разделы «не измерено» не заменять оценками.
4. Проверить, что в коммитах нет `.env`, клиентских файлов, `temp/` и ключей.
5. Согласовать с собственником: коэффициенты, форматы листов, допуск по
   кромке/фурнитуре (см. PROGRESS.md → «Открытые блокеры»).

## 6. Откат

* Код: `git revert <коммит>` или переключение на предыдущий тег/коммит и
  повторный деплой. Основная ветка `commit-changes` в этой работе не менялась.
* БД: остановить процессы, `scripts/restore_db.py --backup <копия> --force`.
  Миграции в этой ветке не добавлялись (голова прежняя), поэтому откат схемы
  не требуется.
* Конфигурация: вернуть предыдущий `.env` (в Git не хранится). При откате
  `POLICY_VERSION` на неизвестную версию КП будет заблокировано — это
  ожидаемое fail-closed поведение.

## 7. Известные ограничения (не скрывать при приёмке)

* Распознавание VLM в этой сессии не прогонялось (нет платных вызовов);
  отчёт стенда помечает раздел «не измерено».
* Допуск ≤5 % по материалам не достигнут: сравнение с расчётом менеджера
  показывает расхождение в определении числа листов (см. отчёт).
* Кромка по торцам и фурнитура в выгрузке ПРО100 отсутствуют — их точность
  измерить нечем без технолога.
* Объектная авторизация веб-расчётов (несколько менеджеров) не реализована:
  сейчас один токен на инстанс, это решение собственника.
* Секреты в истории Git и видимость репозитория — требуют решения
  собственника (ротация ключа, `git-filter-repo`).
