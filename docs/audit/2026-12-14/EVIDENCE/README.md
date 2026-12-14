# EVIDENCE — доказательства аудита 2026-12-14

**HEAD:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
Все данные обезличены: клиентские имена, адреса, телефоны и значения секретов в материалы не включены. Скрипты работают на временных БД и синтетических данных; рабочая `data/furniture.db` не изменялась (кроме чтения).

---

## 1. Состав

| Файл | Что доказывает |
|---|---|
| `pytest_run.log` | 1051 passed, 1 skipped, 72,54 с |
| `pytest_cov.log` | покрытие 70 %, 13 767 statements |
| `diag_scan.txt` | 128 модулей, 277 импортов, 1 цикл, 33 `sqlite3.connect`, мёртвые модули, маршруты web |
| `core_logs.txt` | E1–E6: детали теряются, joint nesting пуст, цены путей расходятся, Excel-строка 4 из 10 |
| `finance_logs.txt` | контрольный расчёт 100 000 ₽ (0 ₽ расхождения), OrderTotals −1 613 ₽, прибыль ×3,15 |
| `web_logs.txt` | IDOR: перезапись чужого заказа, смена владельца, DELETE 405, заморозка КП |
| `storage_logs.txt` | Postgres → SQLite fallback, JSON-импорт 3→1 версия, owner → local |
| `concurrency_logs.txt` | 10 потоков → 3 UNIQUE-ошибки, 7 версий из 10 |
| `bazis_stale_logs.txt` | returncode=1 → ready_for_review, cost 999 999, размеры/модули теряются |
| `test_b_logs.txt` | 600→650: детали +50, кромка 14,762→15,162 м, дно 604 при модуле 600 |
| `test_cd_logs.txt` | C: 1/2/3 тумбы, листы 2/2/3, материал ×N; D: 4 изделия, общие расходы один раз |
| `recognition_logs.txt`, `recognition_metrics.json` | 11 листов, 32 модуля, 48 дверей; габарит 4/4, двери 2/3 |
| `db_logs.txt` | 17 таблиц, 4 заказа, 39 версий, 4 approval, integrity ok, WAL, FK=0 |
| `pip_audit.txt` | 92 строки advisories (с дублями) |
| `index.png` | фактическая главная страница (только dropzone) |
| `order.png` | фактическая страница заказа (ручные суммы, нет спецификации) |
| `scripts/` | воспроизводимые скрипты всех экспериментов |

---

## 2. Как воспроизвести

Из корня репозитория, PowerShell:

```powershell
# окружение
.\.venv\Scripts\python.exe --version

# тесты
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q --cov=app --cov-report=term:skip-covered

# архитектура
.\.venv\Scripts\python.exe _audit_work\2026-12-14\diag_scan.py

# деньги
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_finance.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_core.py

# заказ и IDOR (временная БД)
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_web.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_storage.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_concurrency.py

# БАЗИС
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_bazis_stale.py

# испытания B/C/D
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_test_b.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_test_cd.py

# распознавание по кэшу (без платных вызовов)
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_recognition.py

# три комплектации
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_variants.py

# БД
.\.venv\Scripts\python.exe _audit_work\2026-12-14\inspect_db.py
```

Скрипты в `EVIDENCE/scripts/` идентичны; пути `_audit_work/...` в них можно заменить на `docs/audit/2026-12-14/EVIDENCE/scripts/`.

Для UTF-8 в консоли:

```powershell
$env:PYTHONIOENCODING='utf-8'
```

---

## 3. Контрольный расчёт (сводка)

Вход: закупка 100 000 ₽.

| Показатель | Ручной расчёт | Код | Δ |
|---|---:|---:|---:|
| Изготовление | 80 000 | 80 000 | 0 |
| Проектирование | 8 000 | 8 000 | 0 |
| Прочие | 5 000 | 5 000 | 0 |
| Монтаж | 48 243 | 48 243 | 0 |
| Полная себестоимость | 243 743 | 243 743 | 0 |
| Прибыль 30 % | 73 123 | 73 123 | 0 |
| Техдиректор | 4 753 | 4 753 | 0 |
| База | 321 619 | 321 619 | 0 |
| Наличка | 331 619 | 331 619 | 0 |
| Безнал | 363 780,90 | 363 780,90 | 0 |

Тот же заказ через `OrderTotals`: наличка 330 006 (−1 613), безнал 361 756,60 (−2 024,30).

Чистая прибыль: отчёт 191 351 (база 225 119 − налог 33 768) против фактической 60 670 (прибыль 71 376 − налог 10 706). Завышение ×3,15.

---

## 4. Ограничения

- Платные VLM-вызовы не выполнялись; распознавание оценено по `data/recognition_cache` (11 листов).
- GUI БАЗИС не запускался; оркестратор проверен симуляцией (`exp_bazis_stale.py`).
- Telegram вживую не проверялся.
- PostgreSQL не поднимался; проверена логика выбора БД.
- Один прогон тестов; флаки не выявлялись серией.
- **Побочный эффект прогона тестов:** `tests/test_order_web.py` пишет в рабочую `data/furniture.db` (дефект TST-03). Аудит обнаружил там только тестовые заказы `itg-order-1`, `iso-A`, `iso-B`, `itg-frozen-1`; записи не удалялись. Перед следующими прогонами рекомендуется изолировать БД.

---

## 5. Чего в EVIDENCE нет и почему

- Значений секретов и точных путей с именами клиентов.
- Содержимого `data/furniture.db`, `orders.json`, `проекты дизайнера/`, `KP/`, `pdfs/`.
- Полных логов БАЗИС с клиентскими данными.
- Коммерческих PDF/Excel клиентов.

Эти материалы остаются на рабочей машине и не должны попадать в публичный репозиторий.
