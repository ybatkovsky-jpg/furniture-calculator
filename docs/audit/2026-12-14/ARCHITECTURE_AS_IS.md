# Архитектура AS-IS — furniture-calculator

**Дата аудита:** 2026-12-14
**Ветка:** `reconstruction-engine-plan`
**HEAD:** `43a98dfe9cd46cb62f575af9870e2612cc80764b`
**Метод:** статический анализ импортов (`ast`), чтение кода, воспроизводимые offline-эксперименты. Документация проекта как доказательство не использовалась.

---

## 1. Общая картина

Проект вырос из Telegram-бота «чертёж → смета» в несколько параллельных контуров:

1. **Telegram-бот** (`app/bot/`) — загрузка изображений/PDF, распознавание, расчёт, Excel, КП, проекты.
2. **Web-панель** (`app/web/server.py`, 2 359 строк) — загрузка, распознавание, расчёт, Excel/КП, утверждение, заказы.
3. **Offline-скрипты** (`scripts/`, 110 файлов) — эксперименты по БАЗИС, CV, раскрою, прайсу, приёмке, реконструкции.
4. **Библиотека конструкций** (`docs/module_library_2026-12-13.json`, 46 модулей + `app/domain/parametric_templates.py`, 15 шаблонов).

Единого приложения, которое проводит заказ от фото до КП, **нет**. Есть три слоя, связанные файлами и ручными запусками.

Метрики (рабочее дерево, SHA выше):

| Показатель | Значение |
|---|---:|
| Отслеживаемых файлов | 650 |
| Python-файлов | 395 |
| Строк Python (tracked) | 58 663 |
| Модулей в `app/` | 128 |
| Строк в `app/` | 31 682 |
| Внутренних импортов | 277 |
| Циклов импорта | 1 |
| Скриптов в `scripts/` | 110 |
| Тестовых файлов | 136 |
| Размер рабочего каталога | ~4,4 ГБ (включая `.venv`, артефакты, 78 МБ `sam2_t.pt`) |

---

## 2. Слои и фактические зависимости

```
app/
├── bot/                 Telegram: handlers, FSM, keyboards, middlewares
├── web/                 FastAPI: загрузка, распознавание, расчёт, КП, заказы
├── services/            бизнес-логика (48 модулей)
│   ├── importing/       PDF/JPG/PNG/STO/details.txt
│   ├── image_analyzer   VLM + OCR + сборка модулей
│   ├── calc_engine      компоненты сметы (расчёт №1)
│   ├── cost_calc        финальные деньги (расчёт №2)
│   ├── order_calc       заказ из изделий (расчёт №3)
│   ├── calculation_service  оркестрация пересчёта бота
│   ├── kp_variants      три комплектации
│   ├── order_store      заказы/версии (sqlite3)
│   └── ...
├── domain/              чистые модели: parts, bom, nesting, estimate, cost_lines
├── models/              SQLAlchemy-модели
├── db/                  сессии, URL, время
└── config.py            Pydantic Settings
```

Ключевой факт: **`app/` не импортирует ни один модуль БАЗИС** (`bazis_spec`, `bazis_tree_import`) и **ни один CV-модуль** (`Grounding DINO`, `SAM 2`). Это отдельные скрипты.

### 2.1. Фактические потоки данных

**Поток A — изображение → смета (бот/веб):**

```
JPG/PNG/PDF
  → pdf_renderer / importing
  → image_prep (яркость, резкость, наклон)
  → image_analyzer.analyze_page
      ├── recognition_cache (sha256 image + prompt)
      ├── VLM (deepseek/локальный/…)
      ├── dim_ocr (Tesseract) + scale_calc
      ├── module_matcher (JSON-библиотека 46 модулей)
      ├── template_selector (15 шаблонов)
      ├── projection_dedup (многоракурсные листы)
      └── recognition_quality (coverage/flags)
  → calc_engine.calculate_full_cost
      ├── quantity_calc (количества ДСП/фурнитуры)
      ├── bom.build_bom → parts
      ├── nesting.nest_parts_guillotine
      ├── cost_lines (SKU/цена/источник)
      └── cost_calc.calculate_cost (финальные деньги)
  → quote_from_result (снимок)
  → Excel (template_filler) / КП (kp_pdf, kp_docx) / ответ в чат
```

**Поток B — заказ из нескольких изделий (веб `/order`):**

```
JSON с products[{material, edge, facade, hardware, countertop}]  ← ВВОДИТ МЕНЕДЖЕР ВРУЧНУЮ
  → order_calc.calculate_order
      ├── cost_calc.calculate_cost (повторно, без замера/доставки)
      ├── joint_nesting (только отчёт)
      └── + замер 2 500 + доставка 10 000
  → order_store.save_order (sqlite3 + JSON-снимок)
  → order_export (markdown/Excel) / kp (markdown)
```

**Поток C — БАЗИС (offline, вручную):**

```
CONFIRMED_STRUCTURE.json
  → acceptance_orchestrator (C:\Users\Public\…)
  → BazisGateway inbox/outbox (файловый IPC)
  → model_pipeline (MODEL_COST.json)
  → acceptance_result (preliminary/ready)
```

**Поток D — три комплектации:**

```
approved snapshot / modules
  → kp_variants.build_variants
      ├── выбор ЛДСП/фасада/кромки/петель/ящиков по имени и цене
      ├── calculate_full_cost × 3
      └── пост-фактум скидка (умножение)
```

---

## 3. Параллельные расчётные пути

Это главная архитектурная проблема. Деньги считаются в **трёх** местах:

| Путь | Вход | Что считает | Выход |
|---|---|---|---|
| `calc_engine.calculate_full_cost` | модули, материалы, фурнитура | компоненты + `cost_calc` | `CalculationResult`, `cost_breakdown` |
| `order_calc.calculate_order` | `OrderProduct` (деньги) | заново те же поля `cost_calc` | `OrderTotals` |
| `kp_variants.build_variants` | модули | `calculate_full_cost` + ручная скидка | `Variant` |

`calculation_service.preview` делает **оба**: сначала `calculate_full_cost`, затем `calculate_order([product_from_result(...)])`, затем `apply_order_totals` перезаписывает финальные поля. То есть на один расчёт — два финальных расчёта и потеря исходного результата (мутация in-place).

Числовое следствие (контрольный пример, закупка 100 000 ₽):

| Показатель | `calculate_full_cost` | `calculate_order` | Δ |
|---|---:|---:|---:|
| Монтаж | 48 243 | 47 626 | −617 |
| Полная себестоимость | 243 743 | 240 626 | −3 117 |
| Прибыль | 73 123 | 72 188 | −935 |
| Наличка | 331 619 | 330 006 | **−1 613** |
| Безнал | 363 780,90 | 361 756,60 | **−2 024,30** |

Источник: `EVIDENCE/finance_logs.txt`, эксперимент `_audit_work/2026-12-14/exp_finance.py`.

---

## 4. Роль компонентов CV/VLM/БАЗИС (фактически)

| Компонент | Где | Фактическая роль | Статус |
|---|---|---|---|
| Tesseract OCR | `app/services/dim_ocr.py` | читает числа размерных линий, заземляет габарит | **работает**, используется в `analyze_page` |
| VLM DeepSeek/локальный | `image_analyzer.py` | фасады, зоны, ширина, материалы, confidence | **работает**, платный, 76–128 с/лист |
| Grounding DINO | `scripts/cv_service.py:37` | zero-shot детекция объектов | **эксперимент**, не в `app/`, нет в requirements |
| SAM 2 | `scripts/cv_service.py:41` | маски по bbox | **эксперимент**, вес `sam2_t.pt` 78 МБ вне Git |
| `reconstruct_structure.py` | `scripts/` | bbox/маски → модули, библиотечные ширины | **эксперимент**, хардкод `C:\Users\Public\…` |
| Библиотека 46 модулей | `docs/module_library_2026-12-13.json` | подбор конструкции по типу/габаритам | **работает**, JSON, не БАЗИС |
| 15 параметрических шаблонов | `app/domain/parametric_templates.py` | генерация BOM | **работает** |
| БАЗИС Gateway | `C:\Users\Public\BazisGateway` | сборка `.b3d`, панели, профили | **частично**, offline, файловый IPC |
| MCP-сервер БАЗИС | `scripts/bazis_mcp_server.py` | контракт 17 инструментов | **контракт**, GUI не запускался в аудите |
| Визуализация | — | фотореалистичного рендера нет; есть PNG-превью | **отсутствует** |

---

## 5. Мёртвый и неподключённый код

По графу импортов (нет ни одного импортёра в `app/`, кроме тестов/скриптов):

| Модуль | Строк | Что должно было делать | Факт |
|---|---:|---|---|
| `app/services/completeness.py` | ~180 | проверка обязательных элементов (петли/ручки/ящики/стенка) | **не вызывается** из KP-пути |
| `app/services/two_pass.py` | ~150 | согласие двух проходов VLM | не используется |
| `app/services/recognition_modes.py` | ~250 | режимы распознавания | не используется |
| `app/services/bazis_spec.py` | 134 | парсер штатной спецификации БАЗИС | только тесты |
| `app/services/bazis_tree_import.py` | ~80 | дерево БАЗИС → спецификация | только тесты |
| `app/services/kp_generator.py` | 446 | старый генератор КП | мёртвый |
| `app/services/fastener_calc.py` | ~200 | расчёт крепежа | не импортируется в app |
| `app/services/edge_calc.py` | ~100 | старый расчёт кромки | заменён `quantity_calc`, остался |
| `app/domain/accuracy.py` | — | метрики точности | не используется |
| `app/domain/material_methods.py` | — | методы раскроя | только тесты |

При этом `completeness.check_modules` содержит именно ту проверку, которой не хватает гейту КП (петли при дверях, ручки, ящики, задняя стенка). Она написана — и не подключена.

---

## 6. Глобальное состояние и связанность

- `app/web/server.py:102` — `QUOTES: dict[str, dict]` — глобальный кэш смет в памяти процесса.
- `app/web/server.py:155-180` — `_RECENT_RECOGNITIONS` — глобальный rate-limit.
- `app/config.py` — единый `settings`, читается из `.env` при импорте; тесты меняют его атрибуты.
- `image_analyzer` хранит состояние распознавания в `self._projection`, `self._notes`, `self._image_flags` — один экземпляр на запрос, но поля общие для проходов.
- `order_store` открывает **новое** sqlite3-соединение на каждую операцию и создаёт таблицы при каждом connect.

Цикл импорта: `image_analyzer → projection_dedup → image_analyzer` (тип `RecognizedModule`). `diag_scan.py` фиксирует ровно 1 цикл.

---

## 7. Жёсткие зависимости от машины

| Место | Путь |
|---|---|
| `scripts/acceptance_orchestrator.py:16-17` | `C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02`, `C:\Users\Public\BazisGateway` |
| `scripts/model_pipeline.py:21` | `C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02` |
| `scripts/reconstruct_structure.py:14` | `C:\Users\Public\…\experiment` |
| `scripts/cv_service.py:16` | `C:\Users\Public\…\experiment` |
| `scripts/pro100_export.py:26` | `D:/…/PRO100/PRO100v7.08x64/PRO100.exe` |
| `app/services/kp_generator.py:66`, `kp_pdf.py:34` | `C:/Windows/Fonts/arial.ttf` |
| `app/services/recognition_modes.py:242` | `C:/Windows/Fonts/arialbd.ttf` |
| `app/bot/handlers/order.py:12` | `http://127.0.0.1:8000/order` |
| `app/web/server.py:92` | `DB_PATH = ROOT / "data" / "furniture.db"` (в обход `DATABASE_URL`) |
| `app/services/kp_variants.py:26` | `DB_PATH` — свой путь, sqlite3 |
| `app/services/price_match_store.py:9` | `DB_PATH` — свой путь, sqlite3 |

Это не «настройки по умолчанию», а единственный путь: на другой машине часть конвейера падает или пишет не туда.

---

## 8. Несовместимые модели данных и потери при преобразовании

| Преобразование | Что теряется | Доказательство |
|---|---|---|
| `CalculationResult → OrderProduct` | все детали (`parts=[]`), кромка по торцам, сверловка, текстура | `order_calc.py:254-273`; E1/E6 |
| `CalculationResult → OrderTotals` | `delivery_internal`, `risk_reserve`, `min_margin` | `order_calc.py:203-230` |
| `OrderTotals → CalculationResult` | исходные `subtotal`, `profit`, `installation` затираются | `order_calc.py:276-298` |
| `orders.json → SQLite` | версии (3→1), owner | `order_store.py:161-177` |
| `web_quote → order` | quote_id, смета, деталировка не связаны с заказом | `server.py:2195-2219` |
| `Модуль распознавания → BOM` | тип/зона → шаблон, но не материалы/толщины | `bom.py:55-75` |
| `БАЗИС .b3d → спецификация` | ширина/глубина/высота, отверстия, часть модулей | `acceptance_orchestrator.py:32-38` |
| `Вариант КП → цена` | скидка применяется после расчёта, налоги/маржа не пересчитываются | `kp_variants.py:292-298` |

---

## 9. Хранилища (кратко; подробно — `DATA_STORAGE_MAP.md`)

- **SQLite** `data/furniture.db` — 17 таблиц, `integrity_check=ok`, WAL.
- **Alembic** — 12 миграций, одна голова `c8f1e3a5b7d2`; таблицы `orders*` в миграциях отсутствуют.
- **JSON** `data/orders.json` — 3 заказа, будет переименован при первом старте (`migrate_json`).
- **Файлы** `data/projects/`, `data/recognition_cache/` (38 файлов), `temp/`, `output/`, `backups/`.
- **PostgreSQL** — заявлен (`docker-compose.postgres.yml`, `asyncpg`, `psycopg`), но заказы при `DATABASE_URL=postgres…` всё равно идут в `data/furniture.db`.

---

## 10. Вывод по архитектуре

Сильные стороны:

- Чёткие доменные модули (`parts`, `bom`, `nesting`, `estimate`, `cost_lines`), типизация, `ruff` чист.
- Реальный геометрический раскрой (Guillotine/MaxRects/Skyline) с текстурой и пропил-параметрами.
- Каноническая `Estimate` с Decimal, SKU, версией прайса и проверками.
- Хорошая основа для одного расчётного пути — она уже почти собрана, но не замкнута.

Слабые стороны:

- Три расчётных пути и два финальных расчёта.
- Заказной слой не связан с деталировкой: деньги вводятся вручную.
- БАЗИС и CV — отдельные offline-скрипты с абсолютными путями.
- Гейт КП проверяет финансы и наличие цен, но не конструктивную комплектность.
- Мёртвый `completeness.py` — ровно та проверка, которой не хватает.

**Оценка архитектуры: 4/10.** Основа есть, но целостности «одно приложение — один расчёт — один заказ» нет.
