# STO-05 legacy — назначение владельцев старым расчётам

**Статус:** инструмент готов; владельцы **не назначались** — нет подтверждённого
мэппинга. Это сознательно: произвольное назначение запрещено.

---

## 1. Что сделано

- Миграция `f3b4c5d6e7a8`: таблица `web_quote_owner_audit`
  (`quote_id`, `old_owner`, `new_owner`, `changed_by`, `reason`, `changed_at`).
- `scripts/assign_web_quote_owners.py`:
  - по умолчанию **dry-run**;
  - запись только с `--apply`;
  - назначает только расчёт без владельца (NULL/пусто);
  - существующий owner не перезаписывается;
  - новый owner обязан быть в `WEB_MANAGERS`/`WEB_MANAGER_TOKEN`;
  - каждая запись — строка аудита.
- Рабочая БД переведена на `f3b4c5d6e7a8`; `web_quote_owner_audit` создана,
  `integrity_check=ok`.
- В рабочей БД **5** старых `web_quotes` без владельца; аудит пуст.

## 2. Формат мэппинга

CSV (UTF-8):

```csv
quote_id,owner,reason
<id-1>,manager,перенос старых расчётов
<id-2>,alice,подтверждено менеджером
```

`owner` — identity из `WEB_MANAGERS` (или `manager` при одиночном токене).
`reason` обязателен. Дубли `quote_id` запрещены.

## 3. Порядок

```powershell
# 1. План без изменений
.\.venv\Scripts\python.exe scripts\assign_web_quote_owners.py `
  --mapping owners.csv --changed-by owner

# 2. Проверить план, затем применить
.\.venv\Scripts\python.exe scripts\assign_web_quote_owners.py `
  --mapping owners.csv --changed-by owner --apply
```

После применения:

```sql
select quote_id, old_owner, new_owner, changed_by, reason, changed_at
from web_quote_owner_audit order by id;
```

## 4. Почему не назначено автоматически

- Нет достоверного соответствия «старый quote_id → менеджер».
- Владелец — это право доступа; ошибка откроет чужой расчёт.
- Поэтому нужен явный мэппинг от собственника/менеджера и журнал.

## 5. Тесты

`tests/test_sto05_owner_assignment.py`:

- dry-run не меняет owner и не пишет аудит;
- apply назначает и пишет аудит;
- существующий owner → отказ;
- неизвестный owner → отказ;
- пустой реестр менеджеров → отказ.
