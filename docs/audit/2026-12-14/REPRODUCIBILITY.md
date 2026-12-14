# Воспроизводимость диагностических скриптов аудита

**Дата проверки:** 2026-12-14
**Базовая линия:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Окружение:** Python 3.12.10, `.venv`, Windows 11.

---

## 1. Результат

Все 12 диагностических скриптов запущены из корня репозитория с `PYTHONIOENCODING=utf-8`.
Все завершились с кодом **0**.

| Скрипт | Exit | Строк вывода | Что проверяет |
|---|---:|---:|---|
| `diag_scan.py` | 0 | 215 | архитектура, импорты, мёртвый код, маршруты |
| `exp_core.py` | 0 | 50 | order_calc, product_from_result, строки КП |
| `exp_finance.py` | 0 | 19 | контрольный расчёт, OrderTotals, налог |
| `exp_storage.py` | 0 | 20 | DATABASE_URL, импорт JSON, owner |
| `exp_recognition.py` | 0 | 17 | метрики по кэшу распознавания |
| `exp_test_b.py` | 0 | 33 | адаптация 600→650 |
| `exp_test_cd.py` | 0 | 18 | совместный заказ C/D |
| `exp_bazis_stale.py` | 0 | 19 | stale MODEL_COST, размеры |
| `exp_concurrency.py` | 0 | 9 | конкурентная запись |
| `exp_web.py` | 0 | 44 | IDOR, DELETE, заморозка КП |
| `exp_variants.py` | 0 | 18 | три комплектации |
| `inspect_db.py` | 0 | 24 | таблицы, counts, integrity |

Ключевые числа совпали с аудитом:

- `exp_finance.py`: контрольный расчёт `final=331 619`, `net_profit=191 351,15`;
  OrderTotals `final=330 006`, `DELTA=-1 613`.
- `exp_core.py`: `product_from_result: parts=0`, `joint_nesting groups=0`,
  `KP rows total=44 445,60` против `final_cash=44 445,11`.
- `exp_storage.py`: `postgresql+psycopg://… -> data\furniture.db`;
  импорт JSON `3 версии -> 1`, `owner manager-A -> local`.
- `exp_bazis_stale.py`: `returncode=1 -> ready_for_review`, `cost=999 999`.
- `exp_concurrency.py`: `errors=3`, версии `1..7`.

## 2. Команды

```powershell
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe _audit_work\2026-12-14\diag_scan.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_core.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_finance.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_storage.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_recognition.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_test_b.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_test_cd.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_bazis_stale.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_concurrency.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_web.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\exp_variants.py
.\.venv\Scripts\python.exe _audit_work\2026-12-14\inspect_db.py
```

Копии скриптов: `docs/audit/2026-12-14/EVIDENCE/scripts/`.
При запуске копий из другого каталога нужен `PYTHONPATH` на корень репозитория,
а относительные пути `_audit_work/...` должны существовать.

## 3. Ограничения

- `exp_bazis_stale.py` — симуляция оркестратора с `mock`; реальный GUI БАЗИС не запускался.
- `exp_recognition.py` — чтение кэша; платные VLM-вызовы не выполнялись.
- `exp_web.py` — временная SQLite-БД; рабочая БД не затрагивается.
- Скрипты пишут служебные файлы в `_audit_work/2026-12-14/` (в Git не входит).

## 4. Вывод

Диагностика воспроизводима на зафиксированном SHA. Это позволяет
перепроверять дефекты до/после исправлений без повторного полного аудита.
