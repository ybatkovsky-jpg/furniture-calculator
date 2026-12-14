# HANDOFF — продолжение работы

**Дата:** 2026-12-14 · **Основная ветка:** `reconstruction-engine-plan`
**HEAD / remote:** `cc3eff9` · **Тесты:** 1126 passed, 1 skipped · `ruff check app` — чисто.

---

## Last action

Завершён follow-up БАЗИС на worktree `fix/bazis-reliability` (**c59eb9c**):
`module_resize_plan` диагностически собрал 650×858×600 (9 панелей, 9→9,
reload совпал, 160 объектов, файл 236 509 байт), а для 600 подготовлены
7 групп сопоставления и known subtotal 9 449,47 / 11 789,32 / 15 580,35 ₽.

Отчёт: `docs/audit/2026-12-14/BAZIS_FOLLOWUP_650_2026-12-14.md`.

---

## Текущее состояние

- **25 VERIFIED, 9 IN_PROGRESS, 26 OPEN.** Реестр —
  `docs/audit/2026-12-14/DEFECT_STATUS.csv`.
- **БАЗИС:** 650 — diagnostic PASS, но `production_verified=false`;
  технолог не подтверждал соединения/сверловку/кромки/зазоры.
  600: 33 ценовых + 15 фурнитурных missing; подтверждённых `price_matches`
  — 0. Фасадный CAD-объект исключён из фурнитуры.
- **REC-02:** пилот 16 объектов, 9 подтверждённых, 7 pending; нужно 30–50.
- **REC-04:** CPU CV 12,4 с cold / 40,26 с warm; VLM 143,6 с; расчёт 0,02 с;
  GPU нет (`cuda False`); путь с кириллицей даёт CV 500.
- **SEC-03:** ключ не отозван, история не переписана — нет разрешения.
- **Worktree:** `D:\БИЗНЕС\ПРО МЕБЕЛЬ\fc-bazis-acceptance`, ветка
  `fix/bazis-reliability`, HEAD `c59eb9c`, чистый. Основная ветка не
  изменялась; merge не было.
- Фоновые процессы: шлюз, BAZIS и CV-сервис остановлены.
- В рабочем дереве только untracked `sam2_t.pt`; в Git он не публиковался.

---

## Next action

1. Открыть `BAZIS_FOLLOWUP_650_2026-12-14.md` и вынести 650-диагностику
   технологу: проверить 9 панелей, 10 rigid-групп, соединения, отверстия,
   пазы, кромки, текстуру, зазоры. Без реального `reviewed_by`/`evidence`
   **не создавать** `reviewed_modules.json`.
2. Если технолог принял — зафиксировать 600 и 650 в reviewed-манифесте
   (с `sha256` исходного 600) и повторить `acceptance_orchestrator.py`
   для A/B/C. Если не принял — сохранить 650 как rejected.
3. По 600: провести решение по 7 группам из
   `600_review\mapping_variants_2026-12-14.json` и по hardware-комплектам;
   только после подтверждения писать `price_matches` с evidence.
4. Для полной стоимости закрыть: кромка K04x43-S/ST (1,2 м), 2 демпфера,
   4 уголка — сейчас без активной цены.

---

## Why

`module_resize_plan` доказал, что геометрия 650 исправима от оригинала 600,
но это только диагностика. Цены и фурнитура без подтверждённых mapping
дают `known subtotal`, а не фактическую закупочную стоимость. Следующий
шаг — решение технолога/собственника, а не новые догадки.

---

## Open threads

- **XML БАЗИС:** API-методы `undefined`; GUI-процесс без окна
  (`MainWindowHandle=0`), XML не получен. Нужна ручная GUI-выгрузка.
- **REC-02:** 9/30–50; 7 страниц `pending`, bbox-разметки нет.
- **REC-04:** GPU-замеры не сделаны; CV не интегрирован в runtime;
  кириллический путь ломает `/detect`.
- **STO-05 legacy:** 5 старых `web_quotes` без owner; нужен явный CSV
  `quote_id,owner,reason`, затем dry-run/apply с аудитом.
- **SEC-03:** ротация ключа и очистка истории — только с разрешением.

---

## Do not

- Не мержить `fix/bazis-reliability` в основную ветку.
- Не менять рабочую `data/furniture.db` и рабочий прайс; использовать
  только копии.
- Не создавать фиктивных подтверждений технолога и `reviewed_modules.json`.
- Не публиковать B3D, прайсы, изображения клиентов и ПДн.
- Не считать CAD object count закупочным количеством.
- Не выдавать 9 449,47 / 11 789,32 / 15 580,35 ₽ за полную фактическую
  стоимость: это known subtotal без S/ST, демпферов и уголков.
- Не запускать два BAZIS-шлюза одновременно.

---

## Быстрый старт

```powershell
git status
git log --oneline -5
Get-Content docs/audit/2026-12-14/BAZIS_FOLLOWUP_650_2026-12-14.md
Get-Content docs/audit/2026-12-14/DEFECT_STATUS.csv | Select-String 'IN_PROGRESS'

# БАЗИС-worktree
git -C 'D:\БИЗНЕС\ПРО МЕБЕЛЬ\fc-bazis-acceptance' status --short
git -C 'D:\БИЗНЕС\ПРО МЕБЕЛЬ\fc-bazis-acceptance' rev-parse --short HEAD
powershell -NoProfile -File docs/bazis/scripts/test_gateway_syntax.ps1
```

Ключевые артефакты:

- `docs/audit/2026-12-14/BAZIS_FOLLOWUP_650_2026-12-14.md`
- `docs/audit/2026-12-14/BAZIS_FOLLOWUP_2026-12-14.md`
- `docs/audit/2026-12-14/BAZIS_REAL_ACCEPTANCE.md`
- `docs/audit/2026-12-14/REC02_REFERENCE_DATASET.md`
- `docs/audit/2026-12-14/REC04_CV_INTEGRATION.md`
- `docs/audit/2026-12-14/DEFECT_STATUS.csv`
