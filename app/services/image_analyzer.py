"""
Сервис для распознавания чертежей мебели через Vision LLM.

Провайдеры (в порядке приоритета):
- Z.ai GLM-5V-Turbo — основной (Vision API с json_object)
- RouterAI.ru GLM-4.6V — быстрый fallback (ru-агрегатор, оплата в ₽)
- RouterAI.ru Qwen3-VL-32B — ансамбль / кросс-валидация (SpatialBench SOTA)
- RouterAI.ru Gemini 2.5 Flash Lite — последний рубеж

Все модели используют унифицированный промпт с few-shot примерами.
Включён response_format: json_object для гарантированного JSON на выходе.
Добавлена валидация размеров модулей (DIMENSION_LIMITS).
"""

import asyncio
import base64
import io
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from app.config import settings
from app.services import image_prep, recognition_cache
from app.services.furniture_defaults import get_rules
from app.services.projections import select_main_projection
from app.services.recognition_draft import build_unscaled_draft, confirmed_width
from app.services.recognition_protocol import door_count_of, scale_ok_meta
from app.services.recognition_quality import assess as assess_composition
from app.services.recognition_uncertainty import (
    annotate_modules,
    confirmation_questions,
)
from app.services.scale_calc import ScaledFacade, calculate_scaled_facades

logger = logging.getLogger(__name__)

# Версия промпта для аудита: меняешь prompts/unified.txt — подними версию.
PROMPT_VERSION = "unified-v2-2026-12-15"


# ================================================================
# ДАТАКЛАССЫ
# ================================================================

@dataclass
class RecognizedModule:
    """Распознанный модуль мебели."""
    type: str          # "lower_base", "upper_base", "penal", "column", "tumbler", "corner"
    width: int         # ширина в мм
    depth: int         # глубина в мм
    height: int        # высота в мм
    quantity: int = 1
    has_glass: bool = False
    facades: dict[str, Any] | None = None
    drawers: dict[str, Any] | None = None
    shelves: int = 0
    shelf_kind: str | None = None
    partitions: int = 0
    niches: int | None = None
    materials: list[str] = field(default_factory=list)
    depth_source: str = "unknown"
    is_corner: bool = False
    # P1-04: распашные ("hinged") или раздвижные ("sliding") двери. Зона даёт
    # значение по умолчанию; явное значение модуля его переопределяет.
    door_system: str | None = None
    # P1-07: способ открывания на уровне модуля (переопределяет проект).
    handle_mode: str | None = None
    # Bounding box (если модель вернула). x/w — в % ширины изображения;
    # y/h промпт не возвращает, поэтому complete=False.
    bbox: dict[str, Any] | None = None  # {"x", "y", "w", "h", "source", "complete"}
    page_id: str | None = None
    projection_id: str | None = None
    physical_object_id: str | None = None
    element_kind: str = "carcass"  # carcass | door | drawer | panel | niche | appliance
    parent_id: str | None = None   # предполагаемый корпус
    confidence: float | None = None
    template_key: str | None = None
    construction: dict[str, Any] | None = None
    assumptions: list[str] = field(default_factory=list)
    source: str = "vlm"
    needs_confirmation: bool = False
    uncertain_fields: list[str] = field(default_factory=list)
    notes: str | None = None  # предупреждения по модулю (например, коррекция ширины)
    # Opt-in sales estimate: preserve separate front sizes and explicit zero shelves.
    sales_fronts: list[dict[str, Any]] | None = None
    sales_explicit_shelves: bool = False
    sales_filling_proposal: dict[str, Any] | None = None


@dataclass
class RecognitionResult:
    """Результат распознавания чертежа."""
    modules: list[RecognizedModule]
    confidence: str   # "high", "medium", "low"
    notes: str | None = None
    zone_type: str | None = None
    materials_mentioned: list[str] = field(default_factory=list)
    model_used: str | None = None


@dataclass
class FacadeData:
    """Данные одного фасада (дверцы)."""
    width_mm: int
    height_mm: int
    zone: str          # "lower" / "upper" / "penal"
    is_corner: bool = False


@dataclass
class FacadeResult:
    """Результат распознавания фасадов."""
    facades: list[FacadeData] = field(default_factory=list)
    confidence: str = "low"
    zone_type: str | None = None
    materials_mentioned: list[str] = field(default_factory=list)
    model_used: str | None = None
    notes: str | None = None


# ================================================================
# ПРОМПТЫ
# ================================================================

# УНИФИЦИРОВАННЫЙ ПРОМПТ — один для всех моделей
# С `response_format: json_object` модель ГАРАНТИРОВАННО вернёт JSON.
# Промпт фокусируется на ТОЧНОСТИ, а не на формате.
# Многоракурсный лист: просим только вид спереди — проверено на 0002 (17 дверей
# из смешанных проекций → 15, истина 15).
FRONT_VIEW_HINT = (
    "На листе несколько видов одной и той же кухни. Описывай ТОЛЬКО вид спереди "
    "(главный фасад): перечисли его корпуса и двери по порядку слева направо. "
    "Не добавляй двери из вида сбоку, сверху и из разрезов."
)

UNIFIED_PROMPT = """Ты — конструктор-технолог мебельной фабрики. Проанализируй чертёж и извлеки ВСЕ мебельные модули в JSON.

ТИПЫ МОДУЛЕЙ (строго):
- lower_base — напольный модуль (стоит на полу, высота 700-900мм, глубина 500-600мм)
- upper_base — навесной модуль (висит на стене, высота 600-1000мм, глубина 280-350мм)
- penal — высокий шкаф от пола до потолка (высота 1800-2500мм, глубина 500-600мм). Всегда с краю!
- corner — УГЛОВОЙ модуль. ВСЕГДА квадратный: ширина=глубина (600×600, 900×900, 1000×1000). ЭТО ОДИН МОДУЛЬ!

ЧТЕНИЕ ЧЕРТЕЖА — УСЛОВНЫЕ ОБОЗНАЧЕНИЯ:
★ Пунктирные треугольники на дверце = направление открывания. Это НЕ отдельный модуль, это маркер одной дверцы!
★ Горизонтальная линия внутри нижней базы = деление на ящики. ВСЯ база — ОДИН модуль, укажи drawers.count = количеству ящиков. НЕ создавай два модуля!
★ Вертикальная линия только в зоне фасада (не доходит до столешницы) = стык двух дверей. Это ОДИН модуль с facades.count=2.
★ Вертикальная линия через ВЕСЬ корпус (от столешницы до пола) = граница между РАЗНЫМИ модулями.
★ Пеналы: на всю высоту кухни, всегда с краю. Левый — часто под холодильник, правый — для коммуникаций.

ОБЩИЕ ПРАВИЛА (нарушение = брак):
1. Один физический корпус = ОДИН модуль. Две дверцы на одном корпусе = 1 модуль с facades.count=2.
2. Шкаф с несколькими фасадами НЕ дробить на несколько модулей.
3. Размерные линии и выноски — НЕ модули, игнорируй их.
4. Планки-заполнители (40-80мм) — НЕ модули, игнорируй.
5. Модуль уже 150мм — скорее всего ошибка: проверь, не дверца ли это.
6. Если точный размер не читается — стандартный (низ: 560×820, верх: 320×720, пенал: 560×2500).
7. ВСЕ размеры в мм, целыми числами. Никаких "см" или "м".
8. Угловой модуль — всегда is_corner=true, width=depth. Глубина угла НЕ бывает 320мм.
9. Пеналы считай отдельно — они не входят в группу нижних/верхних баз.
10. Если видишь «×3» или «3 шт» — quantity=3.

ОПРЕДЕЛИ ЗОНУ (строго одно из): Кухня, Гостиная, Спальня, Детская, Прихожая, Ванная, Гардеробная, Кабинет, Балкон, Столовая, Постирочная.

МАТЕРИАЛЫ: если на чертеже указаны декоры (EGGER H1379, H3158, EXTRAVERT и т.п.) — перечисли в materials.

ПРИМЕР 1 — прямая кухня (3 нижних + 2 верхних):
{"zone_type":"Кухня","materials":["EGGER H1379","EMDIWAY Platinum"],"modules":[{"type":"lower_base","width":600,"depth":560,"height":820,"quantity":3,"has_glass":false,"facades":{"count":1,"type":"doors"},"drawers":{"count":0},"shelves":1,"is_corner":false},{"type":"upper_base","width":600,"depth":320,"height":720,"quantity":2,"has_glass":false,"facades":{"count":1,"type":"doors"},"drawers":{"count":0},"shelves":1,"is_corner":false}],"confidence":"high","notes":""}

ПРИМЕР 2 — угловая кухня (corner 900×900 + 2 нижних + 3 верхних):
{"zone_type":"Кухня","materials":["EGGER H3158","МДФ матовый"],"modules":[{"type":"corner","width":900,"depth":900,"height":820,"quantity":1,"has_glass":false,"facades":{"count":1,"type":"doors"},"drawers":{"count":0},"shelves":0,"is_corner":true},{"type":"lower_base","width":600,"depth":560,"height":820,"quantity":2,"has_glass":false,"facades":{"count":1,"type":"doors"},"drawers":{"count":1},"shelves":1,"is_corner":false},{"type":"upper_base","width":600,"depth":320,"height":720,"quantity":3,"has_glass":false,"facades":{"count":1,"type":"doors"},"drawers":{"count":0},"shelves":1,"is_corner":false}],"confidence":"high","notes":""}

В ответе верни ТОЛЬКО JSON с полями: zone_type, materials, modules, confidence, notes."""


# Старые промпты оставлены для справки и отладки
# (используются только если UNIFIED_PROMPT по какой-то причине не подходит)


# ФАСАДНЫЙ ПРОМПТ — для точного подсчёта фасадов и петель
# Используется Qwen3-VL-235B-Thinking (основная модель с 2026-07)
FACADE_PROMPT = """Ты — конструктор-технолог мебельной фабрики. Проанализируй чертёж и перечисли ВСЕ фасады (дверцы) в JSON.

Фасад = видимая дверца шкафа с ручкой или треугольником открывания.

Для КАЖДОГО фасада укажи:
- width_mm: ширина. Бери с размерной линии. Если размерной линии нет — стандарт: низ/верх 600мм, пенал 600мм
- height_mm: высота. Бери с размерной линии. Если размерной линии нет — стандарт: низ 716мм, верх 596мм, пенал 2500мм
- zone: "lower", "upper", "penal"
- is_corner: true только для углового

ПРОВЕРКА НА ГИГАНТОВ/ЛИЛИПУТОВ:
- Ширина фасада должна быть 250-1200мм. Если получилось меньше 250 или больше 1200 — перепроверь
- Высота нижних 700-900мм, верхних 500-800мм, пеналов 1800-2800мм
- Если размеры выходят за эти пределы — используй стандартные

ПРАВИЛА:
- Каждая видимая дверца = ОДИН фасад
- Пенал: сколько фасадов видишь на чертеже — столько и укажи
- Планки-заполнители — НЕ фасады, игнорируй
- Размеры в мм, целыми числами

ОПРЕДЕЛИ: zone_type, materials, confidence

Верни ТОЛЬКО JSON: {"zone_type":"...","materials":[],"facades":[{"width_mm":600,"height_mm":716,"zone":"lower"},...],"confidence":"...","notes":""}"""


# ПРОМПТ С МАСШТАБОМ — модель даёт bbox, Python считает размеры
SCALE_PROMPT = """Ты — конструктор-технолог мебельной фабрики. Проанализируй чертёж и перечисли ВСЕ фасады (дверцы) с их положением на изображении.

Для КАЖДОГО фасада укажи:
- zone: "lower", "upper", "penal"
- bbox_x_pct: положение левого края фасада в процентах от ширины ИЗОБРАЖЕНИЯ (0-100)
- bbox_w_pct: ширина фасада в процентах от ширины ИЗОБРАЖЕНИЯ (0-100)
- Пеналы указывай отдельно (они не входят в общую ширину нижних/верхних)

Также найди на чертеже ОБЩИЙ ГАБАРИТ нижних баз:
- total_width_mm: общая ширина ВСЕХ нижних баз в мм (цифра с размерной линии)
- Если габарит не указан одной цифрой — сложи все размеры нижних фасадов с чертежа

ЯЩИКИ: горизонтальная линия внутри нижнего фасада = ящики. Если видишь такие линии — укажи номера этих фасадов (начиная с 1) в drawer_indices. Например, если фасады 2 и 3 имеют горизонтальные линии внутри: "drawer_indices": [2, 3]. Если ящиков нет — "drawer_indices": [].

ПРАВИЛА:
- Каждая видимая дверца = ОДИН фасад
- Планки-заполнители — НЕ фасады, игнорируй
- Проценты оценивай визуально, не нужно считать пиксели

ОПРЕДЕЛИ: zone_type, materials, confidence

Верни ТОЛЬКО JSON:
{"zone_type":"...","materials":[],"total_width_mm":3000,
 "facades":[{"zone":"lower","bbox_x_pct":5,"bbox_w_pct":20},...],
 "drawer_indices":[],
 "confidence":"...","notes":""}"""

# ЕДИНЫЙ ПРОМПТ v2 (2026-07-12)
# Объединяет bbox-проценты + типы модулей + материалы в одном запросе.
# Модель читает ОДНО число (total_width_mm) с размерной линии,
# Python вычисляет точные мм через scale_calc.
# ================================================================

_UNIFIED_PROMPT_V2_EMBEDDED = """Ты — конструктор-технолог мебельной фабрики. Проанализируй чертёж мебели (кухня/шкаф ИЛИ отдельное изделие без дверей: кровать, стол, диван, тумба, стеллаж) и верни структурированный JSON по одному изделию на листе.

═══════════════════════════════════════
ТИПЫ МЕБЕЛИ (строго)
═══════════════════════════════════════
- lower_base — напольный модуль (на полу, H=700-900, D=500-600)
- upper_base — навесной модуль (на стене, H=600-1000, D=280-350)
- penal — высокий шкаф от пола до потолка (H=1800-2800, D=500-600). ВСЕГДА С КРАЮ!
- corner — УГЛОВОЙ модуль. ВСЕГДА квадратный: W=D (600×600, 900×900, 1000×1000). ЭТО ОДИН МОДУЛЬ!

═══════════════════════════════════════
УСЛОВНЫЕ ОБОЗНАЧЕНИЯ НА ЧЕРТЕЖЕ
═══════════════════════════════════════
★ Пунктирные треугольники на дверце = направление открывания. Это НЕ отдельный модуль, это одна дверца!
★ Горизонтальная линия внутри нижней базы = деление на ящики. ВСЯ база — ОДИН модуль.
★ Вертикальная линия только в зоне фасада (не доходит до столешницы) = стык двух дверей. ОДИН модуль, facades.count=2.
★ Вертикальная линия через ВЕСЬ корпус (от столешницы до пола) = граница между РАЗНЫМИ модулями.
★ Штриховка/сетка на фасаде = стекло → has_glass=true.
★ Пеналы: на всю высоту кухни, всегда с краю.
★ Шкаф-купе: створки идут внахлёст — КАЖДАЯ видимая створка = ОДИН элемент facades (считай по вертикальным стыкам рам створок); в notes ОБЯЗАТЕЛЬНО пиши «раздвижные двери».

═══════════════════════════════════════
СТАНДАРТНЫЕ РАЗМЕРЫ (если не читается)
═══════════════════════════════════════
| Тип         | Ширина  | Глубина | Высота |
|-------------|---------|---------|--------|
| lower_base  | 600     | 560     | 820    |
| upper_base  | 600     | 320     | 720    |
| penal       | 600     | 560     | 2500   |
| corner      | 900     | 900     | 820    |

ОБЩИЕ ПРАВИЛА (нарушение = брак):
1. Один физический корпус = ОДИН модуль. Две дверцы на одном корпусе = 1 модуль с facades.count=2.
2. Шкаф с несколькими фасадами НЕ дробить на несколько модулей.
3. Размерные линии и выноски — НЕ модули, игнорируй их.
4. Планки-заполнители (40-80мм) — НЕ модули и НЕ дверцы, игнорируй.
5. Модуль уже 150мм — скорее всего ошибка: проверь, не дверца ли это.
6. ВСЕ размеры в мм, целыми числами. Никаких "см" или "м".
7. Угловой модуль — всегда is_corner=true, W=D. Глубина угла НЕ бывает 320мм.
8. Пеналы считай отдельно — они не входят в группу нижних/верхних баз.
9. САНТЕХНИКА (раковина, стиральная/сушильная машина, ванна, полотенцесушитель, унитаз) на чертеже → помещение «Ванная» (санузел), даже если по компоновке похоже на кухню. Кухонная мойка — не санузел.
10. Широкие двери (700–1100мм) на прямой тумбе/ТВ-тумбе/комоде — обычные дверцы: is_corner=false. Угловая дверца ТОЛЬКО если видно, что модуль стоит в углу и W=D.

═══════════════════════════════════════
ЗАДАЧА 1: РАЗМЕРНАЯ ЛИНИЯ (total_width_mm)
═══════════════════════════════════════
Найди ОСНОВНУЮ размерную линию с одним числом — это габарит изделия по ШИРИНЕ.

Для разных изделий линия выглядит по-разному:
- Кухня/гарнитур: горизонтальная линия со СТРЕЛКАМИ (← →) над рядом нижних шкафов, охватывает ВСЕ нижние модули от левого до правого края.
- УГЛОВАЯ (Г-образная) кухня в РАЗВОРОТЕ: фасады вытянуты в ОДНУ непрерывную линию разворота. НЕ складывай длины двух плеч и НЕ удваивай габарит — бери ОДНО число общей длины разворота.
- Шкаф-купе/гардероб/пенал: горизонтальная линия под или над корпусом — полная ширина одного шкафа.
- Прихожая/стеллаж: суммарная ширина всех модулей в ряду.
- Кровать/стол/диван/тумба без дверей: линия ширины (часто со стрелками ← →) под или над изделием — габарит по ширине. Читай её как основную.

ПРОВЕРЬ СЕБЯ:
- Число должно быть >400мм и <8000мм
- Если число <400 — это размер отдельной полки/дверцы, ищи линию над ВСЕМ изделием
- Если видишь несколько размерных линий — бери ту, что ДЛИННЕЕ всех, но НЕ складывай их
- Если кухня и число вышло >8000мм — ты наверняка сложил два плеча угловой кухни или две размерные линии: перечитай ОДНУ линию (общую длину разворота)
- Типичные значения: 600, 800, 1000, 1200, 1500, 1800, 2400, 3000, 3600, 4200, 4800
- Если размерная линия не читается — укажи total_width_mm=0

═══════════════════════════════════════
ЗАДАЧА 1Б: ВЫСОТЫ РЯДОВ (heights_mm)
═══════════════════════════════════════
Высоты читай с ВЕРТИКАЛЬНЫХ размерных линий ТАК ЖЕ, как ширину — с горизонтальных.
Для КАЖДОГО ряда дверей, который есть на чертеже, найди его вертикальную размерную линию с числом:
- lower (нижние базы): вертикальная линия у нижнего ряда (типично 700–900 мм)
- upper (верхние базы): вертикальная линия у навесного ряда (типично 550–750 мм)
- penal (пенал/высокий шкаф): вертикальная линия у пенала (типично 1800–2800 мм)

Верни объект "heights_mm" ТОЛЬКО с зонами, высоты которых прочитал с чертежа:
  "heights_mm": {"lower": 820, "upper": 720, "penal": 2500}

Правила:
- Нужна ВЫСОТА РЯДА = высота фасада/дверцы этого ряда (размер вертикальной размерной линии, приложенной К САМОМУ ряду, со стрелками сверху/снизу ряда). НЕ бери расстояние от пола до нижнего края верхних шкафов, от пола до потолка и т.п.
- Типичные высоты, чтобы проверить себя: кухонные нижние базы 600–900; навесные (upper) 450–1000; пенал/высокий шкаф 1800–2800; шкаф-купе створки 2000–2800.
- Если вертикальной размерной линии у ряда НЕТ или число вне типичного диапазона зоны — НЕ выдумывай: не включай ключ, Python возьмёт стандарт.
- Кровать/стол/диван/тумба без дверей: heights_mm НЕ возвращай (facades пуст).
- Числа целые, в мм. Без "см"/"м".

═══════════════════════════════════════
ЗАДАЧА 2: ПЕРЕЧИСЛИ ВСЕ ДВЕРЦЫ (facades)
═══════════════════════════════════════
Перечисли ВООБЩЕ ВСЕ видимые дверцы на чертеже. Каждая дверца = ОДИН элемент.
НЕ группируй! НЕ пропускай! Считай по одной, слева направо.

Для КАЖДОЙ дверцы:
- zone: "lower" | "upper" | "penal"
- bbox_x_pct: позиция ЛЕВОГО края в % от ширины ИЗОБРАЖЕНИЯ (0-100)
- bbox_w_pct: ШИРИНА в % от ширины ИЗОБРАЖЕНИЯ (0-100)
- bbox_y_pct: верхний край в % от высоты ИЗОБРАЖЕНИЯ (0-100)
- bbox_h_pct: высота в % от высоты ИЗОБРАЖЕНИЯ (0-100)
- kind: door | panel | drawer | niche | appliance (декоративная панель/ниша/техника — НЕ дверь)
- is_corner: true ТОЛЬКО для угловой дверцы

ВАЖНО:
- Оценивай проценты с точностью до 1% (не округляй до 5% или 10%)
- Сумма bbox_w_pct всех НИЖНИХ дверей ≈ их доле на изображении
- Пеналы НЕ включай в сумму нижних (они с краю)
- Планки-заполнители (40-80мм) игнорируй
- Дверца с треугольником открывания = одна дверца (не модуль!)
- Дверца со штриховкой/сеткой = стекло → has_glass_facades
- Дверей на чертеже НЕТ (кровать, стол, диван, тумба/стеллаж без дверей, открытые полки)? Тогда facades: [] — пустой массив. НЕ выдумывай дверцы!
- Шкаф-купе: каждая раздвижная створка = ОДИН элемент facades — створки перекрываются внахлёст, считай по вертикальным стыкам рам.

═══════════════════════════════════════
ЗАДАЧА 3: ЯЩИКИ (drawer_indices)
═══════════════════════════════════════
Горизонтальная линия внутри фасада = деление на ящики (выдвижные ящики).
Ищи такие линии в ЛЮБОМ фасаде: нижние базы, пеналы, высокие шкафы-купе
(в шкафах-купе ящики часто в нижней зоне).

Если видишь горизонтальные линии внутри фасада — укажи НОМЕР этого фасада
(начиная с 1, в порядке перечисления в массиве facades) в drawer_indices.

Пример: если у фасадов №2 и №3 есть горизонтальные линии внутри:
"drawer_indices": [2, 3]
Если в одном фасаде несколько ящиков (2–4 горизонтальные линии), укажи их
число в drawer_counts: {"2": 3}. Если у фасада один ящик — можно не указывать.
Если ящиков нет — "drawer_indices": [], "drawer_counts": {}

═══════════════════════════════════════
МЕБЕЛЬ БЕЗ ДВЕРЦ (кровать, стол, диван, тумба без дверей)
═══════════════════════════════════════
На листе может быть изделие БЕЗ распашных дверей. Если фасады на чертеже НЕ нарисованы — их НЕТ, дверцы НЕ выдумывать!
Вертикальные линии внутри такого изделия — рёбра каркаса/царги, НЕ стыки дверей.

К изделиям без дверей относятся:
- Кровать (каркас, ламели, царги, изголовье, матрас) — дверец нет
- Стол / письменный стол (столешница на опорах) — дверец нет
- Диван / кресло (мягкая мебель) — дверец нет
- Тумба / комод / стеллаж БЕЗ дверей (открытые ячейки и полки) — дверец нет

Правила для мебели без дверей:
1. total_width_mm — прочитай ОСНОВНУЮ размерную линию (габарит по ширине, ЗАДАЧА 1). Линия видна → число НЕ 0.
2. facades: [] — ВСЕГДА пустой массив. НЕ превращай ячейки, полки, спинки, матрас и рёбра каркаса в дверцы!
3. has_glass_facades: [] и drawer_indices: [] — всегда пустые (ящики нумеруются по фасадам, а фасадов нет).
4. notes — обязательно опиши: тип + габарит Ш×Г, например: "кровать 2200×1400, каркас + ламели, дверец нет".
5. Тумба/шкаф С дверцами — это НЕ мебель без дверей: перечисляй дверцы как обычно (ЗАДАЧА 2).

═══════════════════════════════════════
ПРИМЕР 1: прямая кухня (5 дверей)
═══════════════════════════════════════
{"zone_type":"Кухня","materials":["EGGER H1379"],"heights_mm":{"lower":820,"upper":720},"total_width_mm":3000,
 "facades":[
   {"zone":"lower","bbox_x_pct":3,"bbox_w_pct":19,"is_corner":false},
   {"zone":"lower","bbox_x_pct":23,"bbox_w_pct":19,"is_corner":false},
   {"zone":"lower","bbox_x_pct":43,"bbox_w_pct":19,"is_corner":false},
   {"zone":"upper","bbox_x_pct":3,"bbox_w_pct":19,"is_corner":false},
   {"zone":"upper","bbox_x_pct":23,"bbox_w_pct":19,"is_corner":false}
 ],"has_glass_facades":[],"drawer_indices":[],"confidence":"high","notes":""}

═══════════════════════════════════════
ПРИМЕР 2: угловая кухня с пеналом (7 дверей)
═══════════════════════════════════════
{"zone_type":"Кухня","materials":["EGGER H3158","МДФ матовый"],"heights_mm":{"lower":820,"upper":720,"penal":2500},"total_width_mm":3300,
 "facades":[
   {"zone":"lower","bbox_x_pct":2,"bbox_w_pct":26,"is_corner":true},
   {"zone":"lower","bbox_x_pct":28,"bbox_w_pct":13,"is_corner":false},
   {"zone":"lower","bbox_x_pct":41,"bbox_w_pct":13,"is_corner":false},
   {"zone":"lower","bbox_x_pct":54,"bbox_w_pct":14,"is_corner":false},
   {"zone":"upper","bbox_x_pct":28,"bbox_w_pct":13,"is_corner":false},
   {"zone":"upper","bbox_x_pct":41,"bbox_w_pct":13,"is_corner":false},
   {"zone":"penal","bbox_x_pct":72,"bbox_w_pct":13,"is_corner":false}
 ],"has_glass_facades":[3,7],"drawer_indices":[2],"confidence":"high","notes":""}

═══════════════════════════════════════
ПРИМЕР 3: большая кухня (16 дверей)
═══════════════════════════════════════
{"zone_type":"Кухня","materials":["EGGER H1379","EGGER H3158"],"total_width_mm":3600,
 "facades":[
   {"zone":"lower","bbox_x_pct":2,"bbox_w_pct":10,"is_corner":false},
   {"zone":"lower","bbox_x_pct":12,"bbox_w_pct":10,"is_corner":false},
   {"zone":"lower","bbox_x_pct":22,"bbox_w_pct":10,"is_corner":false},
   {"zone":"lower","bbox_x_pct":32,"bbox_w_pct":10,"is_corner":false},
   {"zone":"lower","bbox_x_pct":42,"bbox_w_pct":10,"is_corner":false},
   {"zone":"lower","bbox_x_pct":52,"bbox_w_pct":10,"is_corner":false},
   {"zone":"upper","bbox_x_pct":2,"bbox_w_pct":9,"is_corner":false},
   {"zone":"upper","bbox_x_pct":11,"bbox_w_pct":9,"is_corner":false},
   {"zone":"upper","bbox_x_pct":20,"bbox_w_pct":9,"is_corner":false},
   {"zone":"upper","bbox_x_pct":29,"bbox_w_pct":9,"is_corner":false},
   {"zone":"upper","bbox_x_pct":38,"bbox_w_pct":9,"is_corner":false},
   {"zone":"upper","bbox_x_pct":47,"bbox_w_pct":9,"is_corner":false},
   {"zone":"upper","bbox_x_pct":56,"bbox_w_pct":9,"is_corner":false},
   {"zone":"penal","bbox_x_pct":70,"bbox_w_pct":10,"is_corner":false},
   {"zone":"penal","bbox_x_pct":80,"bbox_w_pct":10,"is_corner":false},
   {"zone":"penal","bbox_x_pct":91,"bbox_w_pct":10,"is_corner":false}
 ],"has_glass_facades":[1,9],"drawer_indices":[],"confidence":"high","notes":""}

═══════════════════════════════════════
ПРИМЕР 4: шкаф-купе в спальню (3 двери)
═══════════════════════════════════════
{"zone_type":"Спальня","materials":["EGGER H3158"],"total_width_mm":1800,
 "facades":[
   {"zone":"upper","bbox_x_pct":3,"bbox_w_pct":31,"is_corner":false},
   {"zone":"upper","bbox_x_pct":35,"bbox_w_pct":31,"is_corner":false},
   {"zone":"upper","bbox_x_pct":67,"bbox_w_pct":31,"is_corner":false}
 ],"has_glass_facades":[],"drawer_indices":[],"confidence":"high","notes":"Шкаф-купе 1800×600×2500, раздвижные двери"}

═══════════════════════════════════════
ПРИМЕР 5: гардеробная (4 модуля)
═══════════════════════════════════════
{"zone_type":"Гардеробная","materials":["LAMARTY H1185"],"total_width_mm":2400,
 "facades":[
   {"zone":"penal","bbox_x_pct":3,"bbox_w_pct":23,"is_corner":false},
   {"zone":"upper","bbox_x_pct":27,"bbox_w_pct":23,"is_corner":false},
   {"zone":"upper","bbox_x_pct":51,"bbox_w_pct":23,"is_corner":false},
   {"zone":"lower","bbox_x_pct":75,"bbox_w_pct":23,"is_corner":false}
 ],"has_glass_facades":[],"drawer_indices":[1,4],"confidence":"high","notes":"Гардеробная 2400×600, ящики в пенале №1 и нижнем модуле №4"}

═══════════════════════════════════════
ПРИМЕР 6: кровать в детской (без дверей)
═══════════════════════════════════════
{"zone_type":"Детская","materials":[],"total_width_mm":2200,"facades":[],"has_glass_facades":[],"drawer_indices":[],"confidence":"high","notes":"Кровать 2200×1400, каркас + ламели, дверец нет"}

═══════════════════════════════════════
ПРИМЕР 7: санузел с колонной под технику (2 двери)
═══════════════════════════════════════
{"zone_type":"Ванная","materials":["ЛДСП влагостойкий"],"heights_mm":{"penal":2480},"total_width_mm":1581,
 "facades":[
   {"zone":"penal","bbox_x_pct":6,"bbox_w_pct":20,"is_corner":false},
   {"zone":"upper","bbox_x_pct":28,"bbox_w_pct":9,"is_corner":false}
 ],"has_glass_facades":[],"drawer_indices":[],"confidence":"high","notes":"Санузел: колонна под стиральную/сушильную машину (ниша под технику без дверей) + верхний шкаф"}

═══════════════════════════════════════
ПРИМЕР 8: TV-тумба с двумя широкими дверцами
═══════════════════════════════════════
{"zone_type":"Гостиная","materials":["EGGER H3158"],"heights_mm":{"lower":300},"total_width_mm":1830,
 "facades":[
   {"zone":"lower","bbox_x_pct":3,"bbox_w_pct":42,"is_corner":false},
   {"zone":"lower","bbox_x_pct":46,"bbox_w_pct":42,"is_corner":false}
 ],"has_glass_facades":[],"drawer_indices":[2],"confidence":"high","notes":"TV-тумба 1830×300, две широкие дверцы — НЕ угловые модули"}

ОПРЕДЕЛИ ЗОНУ (строго одно из): Кухня, Гостиная, Спальня, Детская, Прихожая, Ванная, Гардеробная, Кабинет, Балкон, Столовая, Постирочная.

МАТЕРИАЛЫ: если указаны декоры (EGGER H1379, H3158 и т.п.) — перечисли в materials.

Верни ТОЛЬКО валидный JSON с полями: zone_type, materials, total_width_mm, facades, has_glass_facades, drawer_indices, drawer_counts, confidence, notes.

heights_mm — ОПЦИОНАЛЬНОЕ поле (ЗАДАЧА 1Б): {"lower":820,"upper":720,"penal":2500}. Включай ТОЛЬКО зоны, высоту которых прочитал с ВЕРТИКАЛЬНОЙ размерной линии. Не читается → не включай ключ (Python возьмёт стандарт).

РУБРИКА CONFIDENCE (выбирай строго):
- "high": ОСНОВНАЯ размерная линия прочитана с чертежа И все дверцы пересчитаны по чертежу, одна за другой.
  Для мебели без дверей: "high", если total_width_mm прочитан с размерной линии (пустой facades:[] уверенность НЕ понижает).
- "medium": размеры частично оценены (по типовым значениям) ИЛИ часть дверей определена по косвенным признакам (не по чертежу).
- "low": в основном эвристики и предположения (ширина угадана, дверцы/размерные линии не читаются).

═══════════════════════════════════════
ДЕКОМПОЗИЦИЯ КОМПОЗИЦИИ (обязательно)
═══════════════════════════════════════
1. Каждый видимый корпус — отдельная запись. НЕ сворачивай ряд в одну
   запись: quantity только для одинаковых корпусов, стоящих рядом.
2. Двери одного корпуса — facades.count (это НЕ отдельные модули).
3. Ящики в корпусе — drawers.count; корпус только с ящиками — drawer_unit.
4. Антресоль над шкафом/пеналом (верхний ярус до потолка) — отдельный
   upper_base с height 300–600.
5. Стеллаж без дверей — shelf_unit. Стол, ресепшн, трибуна — open_unit
   с высотой из подсказки. Витрина со стеклом — has_glass=true.
6. Если в тексте позиции указано «N шт» — верни состав ОДНОГО изделия,
   quantity=1: количество изделий учтёт расчёт.
7. Ширину бери из текста позиции, если она там указана; иначе оцени по
   пропорциям, но не ставь всем корпусам одинаковые 600.

═══════════════════════════════════════
НЕОПРЕДЕЛЁННЫЕ ПАРАМЕТРЫ (обязательно)
═══════════════════════════════════════
- Полки, ниши, ящики и материалы указывай только если они читаются на
  чертеже. Не заменяй неизвестное значение нулём.
- Глубину корпуса не угадывай по типовому значению: если нет размерной
  линии или подписи, напиши в notes «глубина не прочитана».
- Фронт ящика указывай через drawer_indices/drawer_counts и НЕ считай его
  распашной дверью.
- Если параметр не читается, добавь в notes строку «не подтверждено: ...».
  Менеджер увидит это в списке подтверждения.
"""


def _load_unified_prompt() -> str:
    """Читает промпт из prompts/unified.txt; при отсутствии/ошибке — встроенный.

    Файл позволяет править промпт без изменения кода (roadmap «Конфиги»).
    Пустой файл тоже откатывается на встроенный вариант.
    """
    path = Path(__file__).resolve().parents[2] / "prompts" / "unified.txt"
    try:
        text = path.read_text(encoding="utf-8").strip()
        if text:
            return text
    except OSError as exc:
        logger.warning("Не удалось прочитать %s (%s) — использую встроенный промпт", path, exc)
    return _UNIFIED_PROMPT_V2_EMBEDDED


UNIFIED_PROMPT_V2 = _load_unified_prompt()


# ================================================================
# ВАЛИДАЦИЯ РАЗМЕРОВ
# ================================================================

# Реалистичные диапазоны размеров мебельных модулей (мм)
DIMENSION_LIMITS = {
    "width":    (250, 2400),   # мин/макс ширина модуля (уже 250мм — фильтрует дверцы-фантомы)
    "depth":    (200, 1200),   # мин/макс глубина
    "height":   (300, 2800),   # мин/макс высота
    "quantity": (1, 30),       # мин/макс количество одинаковых модулей
}

# Допустимые диапазоны высот по типам
TYPE_HEIGHT_LIMITS = {
    "lower_base": (400, 1000),    # напольные: 400-1000мм
    "upper_base": (300, 1200),    # навесные: 300-1200мм
    "penal":      (1500, 2800),   # пеналы: от 1500мм
    "corner":     (400, 1000),    # угловые: как нижние базы
    "column":     (1500, 2800),   # колонны: как пеналы
    "tumbler":    (100, 500),     # тумбы: низкие
}

# Стандартные размеры угловых модулей
VALID_CORNER_SIZES = {600, 900, 1000, 1050, 1100}


def _validate_module(module: "RecognizedModule") -> tuple:
    """
    Проверить реалистичность размеров модуля.
    Возвращает (is_valid: bool, reason: str).
    """
    # Проверка диапазонов
    for dim_name, (lo, hi) in DIMENSION_LIMITS.items():
        if dim_name == "quantity":
            continue  # quantity проверяем отдельно
        val = getattr(module, dim_name, 0)
        if val != 0 and (val < lo or val > hi):
            return False, f"{dim_name}={val} вне [{lo}..{hi}]"

    if module.quantity < 1 or module.quantity > DIMENSION_LIMITS["quantity"][1]:
        return False, f"quantity={module.quantity} вне [1..{DIMENSION_LIMITS['quantity'][1]}]"

    # Проверка высоты по типу модуля
    if module.type in TYPE_HEIGHT_LIMITS:
        lo, hi = TYPE_HEIGHT_LIMITS[module.type]
        if module.height != 0 and (module.height < lo or module.height > hi):
            return False, f"{module.type}: height={module.height} вне [{lo}..{hi}]"

    # Угловой модуль должен быть квадратным
    if module.is_corner or module.type == "corner":
        if module.width != module.depth:
            return False, f"corner не квадратный: {module.width}≠{module.depth}"
        if module.width not in VALID_CORNER_SIZES:
            return False, f"corner нестандартный размер: {module.width}мм"

    # Нулевые размеры — явная ошибка
    if module.width <= 0 or module.depth <= 0 or module.height <= 0:
        return False, f"нулевые размеры: {module.width}×{module.depth}×{module.height}"

    return True, ""


# ================================================================
# ОСНОВНОЙ КЛАСС
# ================================================================

MAX_SINGLE_CARCASS_WIDTH_MM = 1200


def _merge_adjacent_modules(modules: list["RecognizedModule"]) -> list["RecognizedModule"]:
    """
    Постобработка списка модулей: убрать мусор и сгруппировать дубликаты.

    Стратегия (консервативная — precision > recall):
    1. Группировка ТОЛЬКО точных дублей (одинаковые W×D×H×type) → quantity
    2. НЕ сливаем модули разной ширины (это разные шкафы!)
    3. Модули <250мм уже отфильтрованы _validate_module
    """
    if len(modules) <= 1:
        return list(modules)

    # Группируем точные дубликаты
    groups: dict[str, list[RecognizedModule]] = {}
    for m in modules:
        key = f"{m.type}_{m.width}_{m.depth}_{m.height}"
        groups.setdefault(key, []).append(m)

    result = []
    for key, mods in groups.items():
        if len(mods) == 1:
            result.append(mods[0])
        else:
            total_qty = sum(max(m.quantity, 1) for m in mods)
            merged = RecognizedModule(
                type=mods[0].type,
                width=mods[0].width,
                depth=mods[0].depth,
                height=mods[0].height,
                quantity=total_qty,
                has_glass=any(m.has_glass for m in mods),
                facades=mods[0].facades,
                drawers=mods[0].drawers,
                shelves=max(m.shelves for m in mods),
                is_corner=mods[0].is_corner,
                bbox=mods[0].bbox,
            )
            result.append(merged)
            logger.info(f"Merged {len(mods)}× duplicate {key} → qty={total_qty}")

    return result


# Статусы, на которых имеет смысл повторить запрос (перегрузка/троттлинг)
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})


def _retry_delay(attempt: int, response=None) -> float:
    """Пауза перед повтором: Retry-After сервера, иначе 5 → 15 → 30 секунд."""
    if response is not None:
        header = (getattr(response, "headers", {}) or {}).get("Retry-After")
        if header:
            try:
                return min(60.0, max(1.0, float(header)))
            except (TypeError, ValueError):
                pass
    return (5.0, 15.0, 30.0)[min(attempt, 2)]


def _is_retryable_error(error: Exception) -> bool:
    """Повторяем только временные сбои.

    НЕ повторяем:
    - `ConnectError` (никто не слушает порт) — постоянное состояние: локальный
      сервер выключен, повторы лишь тормозят переход к следующему провайдеру;
    - `TimeoutException` — 180 с уже потрачены; если облако не ответило за это
      время, дешевле сразу попробовать следующего провайдера, чем ждать ещё
      2×180 с (был случай: лист «кровать» висел 9 минут на трёх таймаутах).
    """
    return isinstance(error, (httpx.ReadError, httpx.RemoteProtocolError))


class GeminiImageAnalyzer:
    """
    Анализатор изображений чертежей через Vision LLM.

    Провайдеры:
    0. Локальный сервер (Qwen3.8 GGUF, OpenAI-compatible) — если настроен LOCAL_LLM_API_URL
    1. RouterAI.ru Qwen3-VL-235B — основной (bbox + типы модулей)
    2. Z.ai GLM-5V-Turbo — fallback (быстрый, дешёвый)
    """

    # Конфигурация моделей (см. config/models.yaml)
    PRIMARY_MODEL = "qwen/qwen3-vl-235b-a22b-thinking"
    FALLBACK_MODEL = "glm-5v-turbo"

    def __init__(self):
        """Инициализация HTTP клиента."""
        self.zai_key = settings.zai_api_key
        self.openrouter_key = settings.openrouter_api_key
        self.routerai_key = settings.routerai_api_key
        self.routerai_url = settings.routerai_api_url
        self.primary_model = settings.vision_model
        self.api_url = settings.vision_api_url

        # Локальный LLM-сервер (OpenAI-compatible), если настроен
        self.local_llm_url = settings.local_llm_api_url.rstrip("/")
        self.local_llm_key = settings.local_llm_api_key
        self.local_vision_model = settings.local_vision_model

        # DeepSeek Vision (облако, OpenAI-совместимый API)
        self.deepseek_key = getattr(settings, "deepseek_api_key", "")
        self.deepseek_url = getattr(
            settings, "deepseek_api_url", "https://api.deepseek.com/v1/chat/completions"
        )
        self.deepseek_model = getattr(settings, "deepseek_vision_model", "deepseek-flash")

        self.client: httpx.AsyncClient | None = None

        providers = []
        if self.local_llm_url:
            providers.append(f"Local ({self.local_vision_model})")
        if self.deepseek_key:
            providers.append(f"DeepSeek ({self.deepseek_model})")
        providers.append("Z.ai")
        if self.routerai_key:
            providers.append("RouterAI.ru")
        logger.info(
            f"Vision Analyzer: primary={self.primary_model}, "
            f"providers={providers}"
        )

    async def _get_client(self) -> httpx.AsyncClient:
        if self.client is None:
            # Локальный 27B-модель генерирует медленно — даём больше времени
            timeout = 900.0 if self.local_llm_url else 180.0
            self.client = httpx.AsyncClient(timeout=httpx.Timeout(timeout))
        return self.client

    async def close(self):
        if self.client:
            await self.client.aclose()
            self.client = None

    # -----------------------------------------------------------
    # ПУБЛИЧНЫЙ МЕТОД
    # -----------------------------------------------------------

    async def analyze_drawing(
        self,
        image_path: str | Path,
        model: str | None = None,
    ) -> RecognitionResult:
        """
        Простой модульный анализ (одна модель, без ансамбля и цепочек).

        Используется как fallback, если analyze_page() не дал модулей.
        По умолчанию — локальная модель (если настроена), иначе
        FALLBACK_MODEL (glm-5v-turbo через Z.ai).
        """
        model = model or (self._unified_targets() or [("", self.FALLBACK_MODEL)])[0][1]
        provider = self._detect_provider(model)

        logger.info(f"🔄 Fallback: {model} ({provider})")

        try:
            result = await self._try_analyze(image_path, model, provider)
            result.model_used = model

            if result.modules:
                logger.info(
                    f"✅ Fallback: {len(result.modules)} modules, "
                    f"confidence={result.confidence}"
                )
            else:
                logger.warning(f"Fallback {model} вернул пустой результат")

            return result

        except Exception as e:  # noqa: BLE001
            logger.error(f"Fallback {model} error: {type(e).__name__}: {e}")
            return RecognitionResult(
                modules=[],
                confidence="low",
                notes=f"Fallback не удался: {e}",
                model_used=model,
            )

    # -----------------------------------------------------------
    # ФАСАДНЫЙ МЕТОД — основной с 2026-07 (Qwen3-VL-235B-Thinking)
    # -----------------------------------------------------------

    async def analyze_facades(
        self,
        image_path: str | Path,
    ) -> FacadeResult:
        """
        Распознать ВСЕ фасады (дверцы) на чертеже.
        Использует Qwen3-VL-235B-Thinking — точность 93% по фасадам, 98% по петлям.

        Возвращает FacadeResult, который можно сконвертировать в модули
        через facades_to_modules().
        """
        FACADE_MODEL = "qwen/qwen3-vl-235b-a22b-thinking"

        logger.info(f"🎯 Фасадный анализ: {FACADE_MODEL}")

        try:
            result = await self._try_analyze_facades(image_path, FACADE_MODEL, "routerai")
            result.model_used = FACADE_MODEL
            return result
        except Exception as e:  # noqa: BLE001
            logger.error(f"Фасадный анализ не удался: {e}")
            return FacadeResult(
                facades=[],
                confidence="low",
                notes=f"Ошибка фасадного анализа: {e}",
            )

    async def _try_analyze_facades(
        self, image_path: str | Path, model: str, provider: str
    ) -> FacadeResult:
        """Одна попытка фасадного распознавания."""
        client = await self._get_client()

        # Предобработка изображения
        image = Image.open(image_path)
        from PIL import ImageEnhance, ImageFilter
        enhancer = ImageEnhance.Contrast(image)
        image = enhancer.enhance(1.3)
        image = image.filter(ImageFilter.SHARPEN)
        max_size = 1536
        if image.width > max_size or image.height > max_size:
            ratio = min(max_size / image.width, max_size / image.height)
            image = image.resize(
                (int(image.width * ratio), int(image.height * ratio)),
                Image.Resampling.LANCZOS
            )

        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=85)
        image_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')

        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": FACADE_PROMPT},
                {"type": "image_url", "image_url": {
                    "url": f"data:image/jpeg;base64,{image_base64}"
                }}
            ]
        }]

        headers = {
            "Authorization": f"Bearer {self._get_api_key(provider)}",
            "Content-Type": "application/json",
        }

        body = {
            "model": model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 8000,
        }

        url = self._get_api_url(provider, model)
        response = await client.post(url, headers=headers, json=body)
        response.raise_for_status()
        response_data = response.json()

        msg = response_data["choices"][0]["message"]
        response_text = msg.get("content", "") or ""
        if not response_text:
            raise ValueError(f"Empty response from {model}")

        logger.info(f"Facade response ({model[:30]}...): {response_text[:300]}...")

        # Парсим JSON
        cleaned_text = self._extract_json(response_text)
        result_data = json.loads(cleaned_text)

        facades = []
        for f_data in result_data.get("facades", []):
            try:
                facades.append(FacadeData(
                    width_mm=int(f_data.get("width_mm", 0)),
                    height_mm=int(f_data.get("height_mm", 716)),
                    zone=f_data.get("zone", "lower"),
                    is_corner=f_data.get("is_corner", False),
                ))
            except (ValueError, TypeError) as e:
                logger.warning(f"Skipping facade: {e}, data={f_data}")

        return FacadeResult(
            facades=facades,
            confidence=result_data.get("confidence", "low"),
            zone_type=result_data.get("zone_type"),
            materials_mentioned=result_data.get("materials", []),
            notes=result_data.get("notes"),
        )

    # -----------------------------------------------------------
    # ФАСАДНЫЙ МЕТОД С МАСШТАБОМ — bbox + Python = точные размеры
    # -----------------------------------------------------------

    async def analyze_facades_scaled(
        self,
        image_path: str | Path,
    ) -> tuple[list[ScaledFacade], str | None, list[str]]:
        """
        Фасадный анализ с вычислением размеров через bbox + масштаб.

        1. Qwen3-VL-235B-Thinking даёт bbox фасадов + общий габарит
        2. Python считает масштаб и переводит проценты в мм

        Returns:
            (facades: List[ScaledFacade], zone_type, materials)
        """

        SCALE_MODEL = "qwen/qwen3-vl-235b-a22b-thinking"

        logger.info(f"📐 Масштабный анализ: {SCALE_MODEL}")

        try:
            client = await self._get_client()

            # Предобработка
            image = Image.open(image_path)
            from PIL import ImageEnhance, ImageFilter
            enhancer = ImageEnhance.Contrast(image)
            image = enhancer.enhance(1.3)
            image = image.filter(ImageFilter.SHARPEN)
            max_size = 1536
            if image.width > max_size or image.height > max_size:
                ratio = min(max_size / image.width, max_size / image.height)
                image = image.resize(
                    (int(image.width * ratio), int(image.height * ratio)),
                    Image.Resampling.LANCZOS
                )

            buffer = io.BytesIO()
            image.save(buffer, format='JPEG', quality=85)
            image_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')

            messages = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": SCALE_PROMPT},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpeg;base64,{image_base64}"
                    }}
                ]
            }]

            headers = {
                "Authorization": f"Bearer {self.routerai_key}",
                "Content-Type": "application/json",
            }

            body = {
                "model": SCALE_MODEL,
                "messages": messages,
                "temperature": 0.0,
                "max_tokens": 8000,
            }

            url = self._get_api_url("routerai", SCALE_MODEL)
            response = await client.post(url, headers=headers, json=body)
            response.raise_for_status()
            response_data = response.json()

            msg = response_data["choices"][0]["message"]
            response_text = msg.get("content", "") or ""

            # Парсим JSON
            cleaned = self._extract_json(response_text)
            data = json.loads(cleaned)

            total_width_mm = data.get("total_width_mm", 0)
            facades_data = data.get("facades", [])
            zone_type = data.get("zone_type")

            logger.info(
                f"📐 Масштаб: габарит={total_width_mm}мм, "
                f"фасадов={len(facades_data)}"
            )

            if total_width_mm <= 0:
                logger.warning(
                    "Габарит не найден — масштабный анализ невозможен, "
                    "переходим к фасадному/модульному методу"
                )
                return [], None, []

            # Считаем размеры через scale_calc
            facades = calculate_scaled_facades(facades_data, total_width_mm)

            return facades, zone_type, data.get("materials", [])

        except Exception as e:  # noqa: BLE001
            logger.error(f"Масштабный анализ не удался: {e}")
            return [], None, []

    # -----------------------------------------------------------
    # ЕДИНЫЙ АНАЛИЗ СТРАНИЦЫ (v2 — основной метод с 2026-07-12)
    # Один вызов qwen3-vl-235b: bbox + типы модулей + материалы
    # -----------------------------------------------------------

    async def analyze_page(
        self,
        image_path: str | Path,
        return_meta: bool = False,
        hint: str | None = None,
        trace: Any = None,
    ) -> tuple[Any, ...]:
        """
        Единый анализ страницы чертежа.

        1. Qwen3-VL-235B с UNIFIED_PROMPT_V2 (только дверцы + габарит):
           - bbox КАЖДОЙ дверцы в процентах + total_width_mm с размерной линии
           - Python вычисляет точные мм через scale_calc
           - Python группирует дверцы в модули (без помощи модели!)
        2. Если габарит отсутствует → немасштабированный черновик в meta,
           без предположительных размеров и выпуска КП.

        Args:
            return_meta: False (по умолчанию) — прежний 4-элементный кортеж,
                существующие вызовы не ломаются. True — дополнительно 5-й
                элемент meta для протокола стабильности
                (scripts/process_images.py):
                {"total_width_mm": int, "scale_ok": bool, "heights_mm": dict,
                 "door_count": int, "zone_type": str}

        Returns:
            (modules, zone_type, materials, confidence[, meta])
        """
        # Переспрос с уточнением — отдельная версия промпта (и отдельный кэш).
        self._kind_correction = False
        if trace is None:
            trace = getattr(self, "_active_trace", None)
        prompt_text = UNIFIED_PROMPT_V2
        if hint:
            prompt_text = f"{UNIFIED_PROMPT_V2}\n\nУТОЧНЕНИЕ: {hint}"
        if trace is not None:
            try:
                trace.begin_pass(hint)
                trace.set_prompt(prompt_text, version=PROMPT_VERSION)
                trace.stage(
                    "input",
                    image_path=str(image_path),
                    image_name=Path(image_path).name,
                    hint=hint,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось записать вход трассы: %s", exc)

        # Повторяемость: тот же лист + тот же промпт → тот же результат.
        # Модель при temperature=0 всё равно «плывёт» (16 → 19 → 17 дверей),
        # поэтому кэш обязателен, а не оптимизация.
        cached = None
        try:
            cached = recognition_cache.load(image_path, prompt_text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Кэш распознавания недоступен: %s", exc)
        if cached and cached.get("data"):
            payload = cached["data"]
            self._projection = payload.get("projection") or {}
            self._notes = str(payload.get("notes") or "")
            modules = recognition_cache.dicts_to_modules(payload.get("modules") or [])
            modules = self._reclassify_tall_modules(modules)
            annotate_modules(modules)
            zone_cached = payload.get("zone_type")
            if trace is not None:
                try:
                    trace.stage(
                        "cache_hit",
                        cache_file=recognition_cache.cache_path(
                            image_path, prompt_text
                        ).name,
                        raw_facades=(cached.get("raw_observation") or {}).get(
                            "facades"
                        )
                        or [],
                        reconstructed_modules=payload.get("modules") or [],
                        zone_type=zone_cached,
                        total_width_mm=payload.get("total_width_mm"),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать cache-hit трассы: %s", exc)

            # Кэш тоже может содержать многоракурсный ответ — проверяем и
            # переспрашиваем (результат переспроса кэшируется отдельно).
            quality_cached = assess_composition(
                modules, payload.get("total_width_mm") or 0, zone_cached
            )
            if (
                hint is None
                and quality_cached.coverage is not None
                and quality_cached.coverage > 1.10
            ):
                logger.info("Кэш с переполненным покрытием — переспрос по виду спереди")
                return await self.analyze_page(
                    image_path, return_meta=return_meta,
                    hint=FRONT_VIEW_HINT, trace=trace,
                )
            if return_meta:
                meta = self._build_meta(
                    modules,
                    payload.get("total_width_mm") or 0,
                    payload.get("heights_mm") or {},
                    zone_cached,
                )
                meta["from_cache"] = True
                return modules, zone_cached, payload.get("materials") or [], payload.get("confidence") or "low", meta
            return modules, zone_cached, payload.get("materials") or [], payload.get("confidence") or "low"

        targets = self._unified_targets()
        logger.info(
            "🎯 Единый анализ: "
            + ", ".join(f"{provider}:{model}" for provider, model in targets)
        )
        if trace is not None:
            try:
                trace.stage(
                    "targets",
                    targets=[
                        {"provider": provider, "model": model}
                        for provider, model in targets
                    ],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось записать цели трассы: %s", exc)

        try:
            client = await self._get_client()

            # П5: проверяем скан до модели — тёмный/смазанный не читается.
            self._image_flags = []
            self._image_skew = 0.0
            try:
                scan = image_prep.assess(image_path)
                self._image_flags = list(scan.flags)
                self._image_skew = scan.skew_deg
                if not scan.ok:
                    logger.warning("Скан плохого качества: %s", "; ".join(scan.flags))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось проверить качество скана: %s", exc)

            # Предобработка изображения
            image = Image.open(image_path)
            if abs(getattr(self, "_image_skew", 0.0)) > image_prep.SKEW_WARN_DEG:
                image = image_prep.deskew(image, self._image_skew)
                logger.info("Выровнен наклон %.1f°", self._image_skew)
            if trace is not None:
                try:
                    trace.stage(
                        "image_prep",
                        skew_deg=getattr(self, "_image_skew", 0.0),
                        image_flags=list(getattr(self, "_image_flags", []) or []),
                        original_size_px=[
                            int(image.width), int(image.height),
                        ],
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать подготовку изображения: %s", exc)
            from PIL import ImageEnhance, ImageFilter
            enhancer = ImageEnhance.Contrast(image)
            image = enhancer.enhance(1.3)
            image = image.filter(ImageFilter.SHARPEN)
            max_size = 1536
            if image.width > max_size or image.height > max_size:
                ratio = min(max_size / image.width, max_size / image.height)
                image = image.resize(
                    (int(image.width * ratio), int(image.height * ratio)),
                    Image.Resampling.LANCZOS
                )

            buffer = io.BytesIO()
            image.save(buffer, format='JPEG', quality=85)
            image_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
            if trace is not None:
                try:
                    trace.stage(
                        "model_input",
                        processed_size_px=[int(image.width), int(image.height)],
                        resized_from=[
                            int(Image.open(image_path).width),
                            int(Image.open(image_path).height),
                        ],
                        jpeg_quality=85,
                        image_sha256=__import__("hashlib").sha256(
                            buffer.getvalue()
                        ).hexdigest(),
                        prompt_chars=len(prompt_text),
                        prompt_version=PROMPT_VERSION,
                    )
                    trace.save_image(image, "processed_page.jpg", role="processed_page")
                    trace.save_bytes(
                        buffer.getvalue(), "image_sent_to_model.jpg",
                        role="image_sent_to_model",
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать модель-вход трассы: %s", exc)

            messages = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpeg;base64,{image_base64}"
                    }}
                ]
            }]

            # Запрос с фолбэком по провайдерам: упавший/пустой провайдер
            # пропускается, а не обнуляет весь расчёт.
            response_text = await self._unified_request(
                client, targets, messages, trace=trace
            )

            # Парсим JSON
            cleaned = self._extract_json(response_text)
            data = json.loads(cleaned)
            if trace is not None:
                try:
                    trace.stage(
                        "parse_response",
                        raw_text_chars=len(response_text),
                        raw_facades=data.get("facades") or [],
                        raw_facades_count=len(data.get("facades") or []),
                        raw_modules=data.get("modules") or [],
                        raw_modules_count=len(data.get("modules") or []),
                        drawer_indices=data.get("drawer_indices") or [],
                        glass_indices=data.get("has_glass_facades") or [],
                        heights_mm=data.get("heights_mm") or {},
                        zone_type=data.get("zone_type"),
                        total_width_mm=data.get("total_width_mm"),
                        confidence=data.get("confidence"),
                        notes=data.get("notes"),
                    )
                    trace.save_json(data, "parsed_response.json")
                    trace.save_text(response_text, "raw_api_response.txt")
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать парсинг трассы: %s", exc)

            total_width_mm = confirmed_width(data.get("total_width_mm")) or 0
            facades_data = data.get("facades", [])
            glass_indices = set(data.get("has_glass_facades", []))
            drawer_indices = set(data.get("drawer_indices", []))
            heights_mm = data.get("heights_mm") or {}
            zone_type = data.get("zone_type")
            materials = data.get("materials", [])
            confidence = data.get("confidence", "medium")

            logger.info(
                f"📐 Единый: габарит={total_width_mm}мм, "
                f"дверей={len(facades_data)}, "
                f"ящиков={len(drawer_indices)}, "
                f"высоты={heights_mm or 'не прочитаны'}, "
                f"confidence={confidence}"
            )

            # 🔤 OCR-заземление габарита: числа с размерных линий читает OCR,
            # а не догадка VLM (локальная модель при temperature=0 нестабильна
            # на цифрах: 1581↔2581, 1830↔3000). При уверенном OCR-прочтении,
            # расходящемся с ответом модели, total_width_mm заменяется на OCR.
            if settings.ocr_dimensions_enabled and total_width_mm > 0 and facades_data:
                total_width_before_ocr = total_width_mm
                ocr_candidates = []
                ocr_width = None
                ocr_conf = 0.0
                ocr_trustworthy = False
                ocr_applied = False
                try:
                    from app.services.dim_ocr import (
                        extract_dimension_numbers,
                        select_total_width,
                    )
                    ocr_candidates = await extract_dimension_numbers(image_path)
                    ocr_width, ocr_conf = select_total_width(
                        ocr_candidates, total_width_mm
                    )
                    # Достоверность OCR: (а) уверенное чтение, либо
                    # (б) модель дала нереалистичный габарит (>8000мм) — тогда
                    # доверяем крупному OCR-числу (≥1000мм). Это чинит
                    # «удвоение» угловой кухни в развороте (9360 → 4860).
                    ocr_trustworthy = (
                        ocr_width is not None
                        and (
                            ocr_conf >= 0.7
                            or (total_width_mm > 8000 and ocr_width >= 1000)
                        )
                    )
                    if ocr_trustworthy and abs(ocr_width - total_width_mm) > 10:
                        logger.info(
                            f"🔤 OCR: габарит {ocr_width} мм "
                            f"(модель давала {total_width_mm})"
                        )
                        total_width_mm = ocr_width
                        ocr_applied = True
                except Exception:
                    logger.debug("OCR габарита не удался — используем ответ модели", exc_info=True)
                if trace is not None:
                    try:
                        trace.stage(
                            "ocr_width",
                            before_mm=total_width_before_ocr,
                            after_mm=total_width_mm,
                            candidates=ocr_candidates,
                            selected_width_mm=ocr_width,
                            confidence=ocr_conf,
                            trustworthy=ocr_trustworthy,
                            applied=ocr_applied,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать OCR трассы: %s", exc)

            # Габарит не может быть меньше самого широкого модуля: на 3D-рендере
            # OCR принял глубину 600 за ширину, а модель вернула модуль 2000.
            # Поднимаем габарит до ширины модуля, иначе масштаб врёт втрое.
            module_widths = [
                float(m.get("width") or 0)
                for m in (data.get("modules") or [])
                if isinstance(m, dict)
            ]
            if module_widths:
                widest = max(module_widths)
                if total_width_mm > 0 and widest > 0 and total_width_mm < widest * 0.8:
                    logger.warning(
                        "Габарит %s мм меньше модуля %.0f мм — беру ширину модуля",
                        total_width_mm, widest,
                    )
                    total_width_mm = int(widest)

            # Если есть и габарит, и bbox-данные → точные размеры через scale_calc
            scaled_facades = []
            if total_width_mm > 0 and facades_data:
                # Высоты рядов (lower/upper/penal), прочитанные моделью с чертежа,
                # передаём в scale_calc — иначе берутся константы 716/596/2500.
                # Защита от явно абсурдных значений (0/1/9999 от модели).
                def _plausible_height(v):
                    return v if (v is not None and 200 <= int(v) <= 2900) else None

                scaled_facades = calculate_scaled_facades(
                    facades_data,
                    total_width_mm,
                    lower_height_mm=_plausible_height(heights_mm.get("lower")),
                    upper_height_mm=_plausible_height(heights_mm.get("upper")),
                    penal_height_mm=_plausible_height(heights_mm.get("penal")),
                )
                if trace is not None:
                    try:
                        trace.stage(
                            "scale_facades",
                            total_width_mm=total_width_mm,
                            input_count=len(facades_data),
                            output_count=len(scaled_facades),
                            heights_mm=heights_mm,
                            facades=scaled_facades,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать масштаб трассы: %s", exc)
                logger.info(
                    f"📏 Масштаб: {len(scaled_facades)} дверей с вычисленными размерами"
                )
                from app.services.facade_classification import correct_missing_doors

                corrected_doors = correct_missing_doors(
                    scaled_facades, int(data.get("door_count") or 0)
                )
                if trace is not None:
                    try:
                        trace.stage(
                            "correct_missing_doors",
                            corrected=corrected_doors,
                            facades=scaled_facades,
                        )
                        for facade in scaled_facades:
                            if getattr(facade, "corrected", False):
                                trace.changed(
                                    "scale_facades",
                                    "ширина фасада вне допустимого диапазона",
                                    {
                                        "zone": getattr(facade, "zone", None),
                                        "bbox_x_pct": getattr(
                                            facade, "bbox_x_pct", None
                                        ),
                                        "bbox_w_pct": getattr(
                                            facade, "bbox_w_pct", None
                                        ),
                                    },
                                    {
                                        "width_mm": getattr(facade, "width_mm", None),
                                        "corrected": True,
                                    },
                                )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать коррекцию трассы: %s", exc)
                self._kind_correction = corrected_doors > 0
                if corrected_doors:
                    logger.warning(
                        "kind-коррекция: %s фасадов переклассифицированы в двери "
                        "по door_count модели",
                        corrected_doors,
                    )
                # Многоракурсный лист: оставляем одну проекцию, иначе ширины
                # складываются из разных видов и покрытие уходит за 110 %.
                scaled_facades, projection = select_main_projection(
                    scaled_facades, total_width_mm
                )
                self._projection = projection
                if trace is not None:
                    try:
                        trace.stage(
                            "select_main_projection",
                            total_width_mm=total_width_mm,
                            input_widths=projection.get("widths_mm"),
                            chosen=projection.get("chosen"),
                            clusters=projection.get("clusters"),
                            reason=projection.get("reason"),
                            kept_facades=scaled_facades,
                            kept_count=len(scaled_facades),
                            dropped_zones=projection.get("dropped_zones"),
                        )
                        dropped = projection.get("dropped_observations") or []
                        if dropped:
                            trace.event(
                                "excluded",
                                stage="select_main_projection",
                                reason=(
                                    "фасад относится к невыбранной проекции "
                                    "многоракурсного листа"
                                ),
                                objects=dropped,
                            )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать проекции трассы: %s", exc)
                if projection.get("clusters", 1) > 1:
                    logger.info(
                        "🗂 Проекций %s: %s",
                        projection["clusters"], projection.get("reason"),
                    )
            elif total_width_mm <= 0:
                logger.warning("Габарит не найден: сохраняем немасштабированный черновик")
                self._notes = str(data.get("notes") or "")
                self._projection = {}
                draft = build_unscaled_draft(data)
                meta = self._build_meta([], 0, heights_mm, zone_type)
                meta["recognition_status"] = "needs_dimensions"
                meta["unscaled_draft"] = draft
                meta["critical"] = True
                meta["quality_flags"].insert(
                    0, "Нужен подтверждённый габарит; наблюдения модели сохранены"
                )
                if trace is not None:
                    try:
                        trace.stage(
                            "unscaled_draft",
                            observation_count=draft["observation_count"],
                            module_candidate_count=draft["module_candidate_count"],
                            unresolved=draft["unresolved"],
                        )
                        trace.save_json(draft, "unscaled_draft.json")
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать черновик трассы: %s", exc)
                # No metric modules until the scale is established. The
                # legacy tuple remains compatible; consumers of meta can
                # display every observation rather than report no furniture.
                if return_meta:
                    return [], zone_type, materials, "low", meta
                return [], zone_type, materials, "low"

            if not scaled_facades:
                logger.warning("Не удалось вычислить размеры — вернусь к стандартным")
                if trace is not None:
                    try:
                        trace.stage(
                            "abort_no_scaled_facades",
                            total_width_mm=total_width_mm,
                            raw_facades_count=len(facades_data),
                            reason="масштабирование не дало ни одного фасада",
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать остановку трассы: %s", exc)
                if return_meta:
                    return [], zone_type, materials, "low", self._build_meta(
                        [], total_width_mm, heights_mm, zone_type
                    )
                return [], zone_type, materials, "low"

            # Python: создаём модули из фасадов (без помощи модели!)
            # drawer_counts — опциональная карта «фасад → число ящиков» (P1-04).
            raw_drawer_counts = data.get("drawer_counts") or {}
            drawer_counts: dict[int, int] = {}
            if isinstance(raw_drawer_counts, dict):
                for key, value in raw_drawer_counts.items():
                    try:
                        drawer_counts[int(key)] = max(1, min(4, int(value)))
                    except (TypeError, ValueError):
                        continue
            modules = self._facades_to_modules(
                scaled_facades,
                zone_type,
                glass_indices,
                drawer_indices,
                drawer_counts,
                trace=trace,
            )
            if trace is not None:
                try:
                    trace.stage(
                        "facades_to_modules",
                        input_count=len(scaled_facades),
                        output_count=len(modules),
                        modules=modules,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать группировку трассы: %s", exc)
            page_id = Path(image_path).stem
            from app.services.template_selector import select_template

            for module in modules:
                module.page_id = page_id
                module.confidence = {"high": 1.0, "medium": 0.7, "low": 0.4}.get(
                    str(confidence).lower(), 0.5
                )
                module.element_kind = "carcass"
                key, construction, assumptions = select_template(module)
                module.template_key = key
                module.construction = construction
                module.assumptions = assumptions
                if getattr(self, "_kind_correction", False):
                    module.assumptions.append(
                        "двери восстановлены по door_count модели — проверить"
                    )
                module.needs_confirmation = True
                from app.services.module_matcher import apply_best

                apply_best(module)
            if trace is not None:
                try:
                    trace.stage(
                        "template_and_library_match",
                        output_count=len(modules),
                        modules=modules,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать шаблоны трассы: %s", exc)
            from app.services.projection_dedup import deduplicate_modules

            modules = deduplicate_modules(modules, trace=trace)
            if trace is not None:
                try:
                    trace.stage(
                        "deduplicate",
                        output_count=len(modules),
                        modules=modules,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать дедупликацию трассы: %s", exc)
            annotate_modules(modules)
            if trace is not None:
                try:
                    trace.stage(
                        "annotate_uncertainty",
                        output_count=len(modules),
                        modules=modules,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Не удалось записать неопределённости трассы: %s", exc
                    )

            if not modules:
                fallback = recognition_cache.load_previous_nonempty(
                    image_path, prompt_text
                )
                if fallback is not None:
                    fallback_payload, fallback_file = fallback
                    fallback_data = fallback_payload.get("data") or {}
                    fallback_modules = recognition_cache.dicts_to_modules(
                        fallback_data.get("modules") or []
                    )
                    fallback_modules = self._reclassify_tall_modules(
                        fallback_modules
                    )
                    annotate_modules(fallback_modules)
                    fallback_zone = (
                        fallback_data.get("zone_type") or zone_type
                    )
                    fallback_materials = (
                        fallback_data.get("materials") or materials
                    )
                    fallback_confidence = (
                        fallback_data.get("confidence") or confidence
                    )
                    fallback_meta = self._build_meta(
                        fallback_modules,
                        fallback_data.get("total_width_mm")
                        or total_width_mm,
                        fallback_data.get("heights_mm") or heights_mm,
                        fallback_zone,
                    )
                    fallback_meta["from_cache_previous_prompt"] = True
                    fallback_meta["previous_cache_file"] = fallback_file
                    fallback_meta["quality_flags"].append(
                        "текущий ответ пуст — взят предыдущий кэш; "
                        "подтвердить менеджеру"
                    )
                    if return_meta:
                        return (
                            fallback_modules,
                            fallback_zone,
                            fallback_materials,
                            fallback_confidence,
                            fallback_meta,
                        )
                    return (
                        fallback_modules,
                        fallback_zone,
                        fallback_materials,
                        fallback_confidence,
                    )

            # Кладём в кэш только непустой результат: иначе один неудачный
            # ответ модели («0 модулей») навсегда останется в кэше листа.
            try:
                if not modules:
                    raise ValueError("пустой результат не кэшируем")
                recognition_cache.save(
                    image_path,
                    prompt_text,
                    {
                        "modules": recognition_cache.modules_to_dicts(modules),
                        "zone_type": zone_type,
                        "materials": materials,
                        "confidence": confidence,
                        "total_width_mm": int(total_width_mm or 0),
                        "heights_mm": dict(heights_mm or {}),
                        "door_count": int(door_count_of(modules)),
                        "projection": dict(getattr(self, "_projection", {}) or {}),
                        "notes": str(getattr(self, "_notes", "") or ""),
                    },
                    approved=False,
                    attempts=1,
                    raw={
                        "facades": data.get("facades") or [],
                        "drawer_indices": data.get("drawer_indices") or [],
                        "glass": data.get("glass") or [],
                        "zone_type": data.get("zone_type"),
                        "total_width_mm": data.get("total_width_mm"),
                        "confidence": data.get("confidence"),
                    },
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось сохранить кэш распознавания: %s", exc)

            self._notes = str(data.get("notes") or "")
            before_reclassify = [
                {
                    "type": getattr(module, "type", None),
                    "width": getattr(module, "width", None),
                    "height": getattr(module, "height", None),
                }
                for module in modules
            ]
            modules = self._reclassify_tall_modules(modules)
            if trace is not None:
                try:
                    changed = [
                        {
                            "index": index,
                            "before": before,
                            "after": {
                                "type": getattr(module, "type", None),
                                "width": getattr(module, "width", None),
                                "height": getattr(module, "height", None),
                            },
                        }
                        for index, (before, module) in enumerate(
                            zip(before_reclassify, modules, strict=False)
                        )
                        if before.get("type") != getattr(module, "type", None)
                    ]
                    trace.stage(
                        "reclassify_tall_modules",
                        input_count=len(before_reclassify),
                        output_count=len(modules),
                        changed=changed,
                    )
                    for item in changed:
                        trace.changed(
                            "reclassify_tall_modules",
                            "высокий модуль ≥1800 мм переклассифицирован в penal",
                            item["before"],
                            item["after"],
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось записать переклассификацию: %s", exc)

            # Если ширины модулей не сходятся с габаритом (перебор >110 %) —
            # это многоракурсный лист: переспрашиваем, ограничив вид спереди.
            quality_now = assess_composition(modules, total_width_mm, zone_type)
            if (
                hint is None
                and quality_now.coverage is not None
                and quality_now.coverage > 1.10
                and int(getattr(self, "_projection", {}).get("clusters", 1) or 1) <= 1
            ):
                logger.info("Многоракурсный лист — переспрос только по виду спереди")
                return await self.analyze_page(
                    image_path, return_meta=return_meta,
                    hint=FRONT_VIEW_HINT, trace=trace,
                )

            if return_meta:
                return modules, zone_type, materials, confidence, self._build_meta(
                    modules, total_width_mm, heights_mm, zone_type
                )
            return modules, zone_type, materials, confidence

        except Exception as e:  # noqa: BLE001
            logger.error(f"Единый анализ не удался: {type(e).__name__}: {e}")
            if return_meta:
                return [], None, [], "low", self._build_meta([], 0, {}, None)
            return [], None, [], "low"

    @staticmethod
    def _reclassify_tall_modules(modules: list["RecognizedModule"]) -> list["RecognizedModule"]:
        """Высокий модуль (≥1800 мм) — это пенал, а не нижняя база.

        Модель часто ставит высокие шкафы в `lower_base`: на `0002` выходило
        8 нижних дверей и 1 пенал вместо 5 и 3. Для расчёта это важно — у пенала
        другая глубина, полки и нормы.
        """
        for module in modules:
            if (
                getattr(module, "type", "") == "lower_base"
                and (getattr(module, "height", 0) or 0) >= 1800
            ):
                module.type = "penal"
        return modules

    def _build_meta(
        self,
        modules: list["RecognizedModule"],
        total_width_mm,
        heights_mm,
        zone_type,
    ) -> dict[str, Any]:
        """Метаданные попытки для протокола стабильности (чисто, без сети)."""
        quality = assess_composition(
            modules, total_width_mm, zone_type, notes=getattr(self, "_notes", None)
        )
        complete = sum(
            1
            for module in modules
            if (module.bbox or {}).get("complete")
        )
        share = round(complete / len(modules), 3) if modules else 0.0
        flags = list(quality.flags)
        uncertain_modules = [
            {
                "index": index,
                "type": getattr(module, "type", None),
                "uncertain_fields": list(
                    getattr(module, "uncertain_fields", None) or []
                ),
            }
            for index, module in enumerate(modules)
            if getattr(module, "uncertain_fields", None)
        ]
        if uncertain_modules:
            flags.append(
                "неопределённые параметры у "
                f"{len(uncertain_modules)} модулей — подтвердить менеджеру"
            )
        from app.services.dimension_chain import chain_gap

        segment_widths = [
            float(module.width or 0) * max(1, int(module.quantity or 1))
            for module in modules
            if module.type not in {"upper_base"}
        ]
        dimension_chain_gap = chain_gap(float(total_width_mm or 0), segment_widths)
        if (
            dimension_chain_gap is not None
            and float(total_width_mm or 0) > 0
            and dimension_chain_gap > max(200.0, float(total_width_mm) * 0.05)
        ):
            flags.append(
                f"размерная цепочка не сходится на {dimension_chain_gap:.0f} мм"
            )
        if modules and share < 0.8:
            flags.append(
                f"полный bbox у {share:.0%} модулей — координаты y/h не подтверждены"
            )
        return {
            "total_width_mm": int(total_width_mm or 0),
            "scale_ok": bool(scale_ok_meta(modules, total_width_mm or 0)),
            "heights_mm": dict(heights_mm or {}),
            "door_count": int(door_count_of(modules)),
            "zone_type": zone_type or "",
            # Оценка по проверяемым фактам (покрытие, двери на метр) — не от модели.
            "quality_score": quality.score,
            "quality_flags": flags,
            "critical": bool(quality.critical),
            "bbox_complete_share": share,
            "dimension_chain_gap_mm": dimension_chain_gap,
            "coverage": quality.coverage,
            "doors_per_m": quality.doors_per_m,
            "projection": dict(getattr(self, "_projection", {}) or {}),
            "image_flags": list(getattr(self, "_image_flags", []) or []),
            "image_skew_deg": float(getattr(self, "_image_skew", 0.0) or 0.0),
            "uncertain_modules": uncertain_modules,
            "manager_questions": confirmation_questions(modules),
        }

    def _facades_to_modules(
        self,
        scaled_facades: list,
        zone_type: str | None = None,
        glass_indices: set | None = None,
        drawer_indices: set | None = None,
        drawer_counts: dict | None = None,
        allow_wide_carcass: bool = False,
        trace: Any = None,
    ) -> list[RecognizedModule]:
        """
        Python-группировка: отдельные дверцы → модули мебели.

        Правила (P1-03):
        - Дверцы, стоящие рядом по X (bbox_x_pct), одинаковой высоты и близкой
          ширины (±30 мм) — ОДИН корпус: width = Σ ширин дверей, quantity=1,
          facades.count=N. Раньше каждая дверь считалась отдельным корпусом
          (quantity=N, facades.count=1): двухдверный шкаф давал +37% ЛДСП.
        - Угловая дверца (is_corner) → модуль corner.
        - Пенал → всегда отдельный модуль (не группируем).
        - drawer_indices: индексы фасадов с ящиками (1-based);
          drawer_counts: {индекс: число ящиков} — если модель его вернула.
        """
        if not scaled_facades:
            return []

        rules = get_rules(zone_type)
        glass_indices = glass_indices or set()
        drawer_indices = drawer_indices or set()
        drawer_counts = drawer_counts or {}

        modules = []

        def _module_bbox(items: list[tuple[int, Any]]) -> dict[str, Any]:
            """Bbox модуля по фасадам: x/y/w/h из полного bbox фасадов."""
            left = min(item[1].bbox_x_pct for item in items)
            right = max(item[1].bbox_x_pct + item[1].bbox_w_pct for item in items)
            tops = [item[1].bbox_y_pct for item in items]
            bottoms = [
                None
                if item[1].bbox_y_pct is None or item[1].bbox_h_pct is None
                else item[1].bbox_y_pct + item[1].bbox_h_pct
                for item in items
            ]
            complete = all(value is not None for value in tops + bottoms)
            return {
                "x": round(left, 2),
                "y": round(min(tops), 2) if complete else None,
                "w": round(right - left, 2),
                "h": round(max(bottoms) - min(tops), 2) if complete else None,
                "source": "facade_bbox",
                "complete": complete,
            }

        # Группируем по зонам
        from collections import Counter

        kind_counts = Counter(
            str(getattr(sf, "element_kind", "door") or "door").lower()
            for sf in scaled_facades
        )
        logger.info("Типы элементов: %s", dict(kind_counts))
        by_zone = {}
        for i, sf in enumerate(scaled_facades):
            kind = str(getattr(sf, "element_kind", "door") or "door").lower()
            if kind not in {"door", "glass"}:
                # Декоративные панели, ниши, техника и ящики не являются
                # распашными дверями и не должны попадать в счёт дверей.
                if trace is not None:
                    try:
                        trace.exclude(
                            "facades_to_modules",
                            f"элемент kind={kind} не является дверью/стеклом "
                            "и исключён из группировки корпусов",
                            {
                                "zone": getattr(sf, "zone", None),
                                "kind": kind,
                                "width_mm": getattr(sf, "width_mm", None),
                                "height_mm": getattr(sf, "height_mm", None),
                                "bbox_x_pct": getattr(sf, "bbox_x_pct", None),
                                "bbox_y_pct": getattr(sf, "bbox_y_pct", None),
                                "bbox_w_pct": getattr(sf, "bbox_w_pct", None),
                                "bbox_h_pct": getattr(sf, "bbox_h_pct", None),
                            },
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать исключение трассы: %s", exc)
                continue
            zone = sf.zone if sf.zone in ("lower", "upper", "penal") else "lower"
            by_zone.setdefault(zone, []).append((i, sf))

        for zone in ["lower", "upper", "penal"]:
            zone_items = by_zone.get(zone, [])
            if not zone_items:
                continue

            # Сортируем слева направо: группировка по X-смежности (P1-03).
            zone_items.sort(key=lambda x: (x[1].bbox_x_pct, x[1].width_mm))

            i = 0
            while i < len(zone_items):
                idx, sf = zone_items[i]

                # Угловой → отдельный модуль (ТОЛЬКО по явному признаку модели:
                # is_corner=true из JSON). Авто-эвристика «нижний фасад 800–1100мм
                # = угол» УБРАНА — она превращала прямые тумбы/шкафы (две двери
                # по ~900мм) в ложные «угловые модули» с глубиной = ширине.
                is_corner = getattr(sf, 'is_corner', False)

                if is_corner:
                    modules.append(RecognizedModule(
                        type="corner",
                        width=sf.width_mm,
                        depth=sf.width_mm,  # corner: квадратный
                        height=sf.height_mm,
                        quantity=1,
                        is_corner=True,
                        has_glass=(idx + 1) in glass_indices,
                        facades={"count": 1, "type": "doors"},
                        drawers={"count": 1} if (idx + 1) in drawer_indices else None,
                        bbox=_module_bbox([(idx, sf)]),
                        source="facade_bbox",
                        needs_confirmation=True,
                    ))
                    i += 1
                    continue

                # Пенал → ВСЕГДА отдельный модуль (даже если несколько рядом)
                if zone == "penal":
                    modules.append(RecognizedModule(
                        type="penal",
                        width=sf.width_mm,
                        depth=rules.default_depth_lower,  # глубина как у нижних баз
                        height=sf.height_mm,
                        quantity=1,
                        has_glass=(idx + 1) in glass_indices,
                        facades={"count": 1, "type": "doors"},
                        bbox=_module_bbox([(idx, sf)]),
                        source="facade_bbox",
                        needs_confirmation=True,
                    ))
                    i += 1
                    continue

                # P1-03: соседние по X дверцы = один корпус с N фасадами.
                # P1.2: не сливаем без подтверждения в корпус шире 1200 мм —
                # ряд из 7 дверей по 600 мм иначе превращался в «шкаф 4200».
                group = [(idx, sf)]
                carcass_width = sf.width_mm
                right_edge = sf.bbox_x_pct + sf.bbox_w_pct
                capped = False
                j = i + 1
                while j < len(zone_items):
                    jdx, jsf = zone_items[j]
                    gap_pct = jsf.bbox_x_pct - right_edge
                    same_height = abs(jsf.height_mm - sf.height_mm) <= 4
                    similar_width = abs(jsf.width_mm - sf.width_mm) <= 30
                    # 3% ширины листа — допуск на стык/пропил между дверями.
                    if not (same_height and similar_width and gap_pct <= 3.0):
                        break
                    if (
                        not allow_wide_carcass
                        and carcass_width + jsf.width_mm > MAX_SINGLE_CARCASS_WIDTH_MM
                    ):
                        capped = True
                        break
                    group.append((jdx, jsf))
                    carcass_width += jsf.width_mm
                    right_edge = jsf.bbox_x_pct + jsf.bbox_w_pct
                    j += 1

                avg_height = sum(g[1].height_mm for g in group) // len(group)
                any_glass = any((g[0] + 1) in glass_indices for g in group)
                drawer_count = sum(
                    int(drawer_counts.get(g[0] + 1, 1))
                    for g in group
                    if (g[0] + 1) in drawer_indices
                )

                mtype = {"lower": "lower_base", "upper": "upper_base"}.get(zone, "lower_base")
                depth = rules.default_depth_upper if zone == "upper" else rules.default_depth_lower

                if len(group) > 1:
                    logger.info(
                        "🔗 P1-03: %s дверц(ы) по X-смежности → один корпус %d мм, "
                        "фасадов %d",
                        len(group), carcass_width, len(group),
                    )
                    if trace is not None:
                        try:
                            trace.merged(
                                "facades_to_modules",
                                "соседние двери по X-смежности объединены в один корпус",
                                [
                                    {
                                        "zone": getattr(g[1], "zone", None),
                                        "width_mm": getattr(g[1], "width_mm", None),
                                        "bbox_x_pct": getattr(
                                            g[1], "bbox_x_pct", None
                                        ),
                                        "bbox_w_pct": getattr(
                                            g[1], "bbox_w_pct", None
                                        ),
                                    }
                                    for g in group
                                ],
                                {
                                    "type": mtype,
                                    "width_mm": carcass_width,
                                    "height_mm": avg_height,
                                    "facades_count": len(group),
                                },
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning(
                                "Не удалось записать объединение трассы: %s", exc
                            )

                corrected = any(getattr(g[1], "corrected", False) for g in group)
                notes: list[str] = []
                if corrected:
                    notes.append(
                        "Ширина фасада была вне допустимого диапазона — "
                        "скорректирована, проверьте размер"
                    )
                if capped:
                    notes.append(
                        "ряд шире 1200 мм разделён на корпуса — подтвердите, "
                        "если это один широкий корпус"
                    )
                modules.append(RecognizedModule(
                    type=mtype,
                    width=carcass_width,
                    depth=depth,
                    height=avg_height,
                    quantity=1,
                    has_glass=any_glass,
                    facades={"count": len(group), "type": "glass" if any_glass else "doors"},
                    drawers={"count": drawer_count} if drawer_count > 0 else None,
                    bbox=_module_bbox(group),
                    source="facade_bbox",
                    needs_confirmation=True,
                    notes="; ".join(notes) if notes else None,
                ))

                i = j

        for module in modules:
            bbox = module.bbox or {}
            module.projection_id = next(
                (
                    facade.projection_id
                    for facade in scaled_facades
                    if abs(float(bbox.get("x") or -1) - facade.bbox_x_pct) <= 0.5
                    and facade.width_mm <= module.width + 2
                ),
                None,
            )
        return modules

    # -----------------------------------------------------------
    # ОДНА ПОПЫТКА (модульный метод)
    # -----------------------------------------------------------

    async def _try_analyze(
        self,
        image_path: str | Path,
        model: str,
        provider: str
    ) -> RecognitionResult:
        """Одна попытка распознавания с конкретной моделью и провайдером."""
        client = await self._get_client()

        # 1. Загружаем и улучшаем изображение
        image = Image.open(image_path)
        logger.info(f"Изображение: {image.size}, mode={image.mode}")

        # 1a. Повышаем контраст — критические размерные линии и цифры
        from PIL import ImageEnhance, ImageFilter
        enhancer = ImageEnhance.Contrast(image)
        image = enhancer.enhance(1.3)  # +30% контраст

        # 1b. Лёгкое повышение резкости — границы модулей и текст
        image = image.filter(ImageFilter.SHARPEN)

        # 1c. Уменьшаем если больше 1536px (быстрее передача, качество достаточное)
        max_size = 1536
        if image.width > max_size or image.height > max_size:
            ratio = min(max_size / image.width, max_size / image.height)
            image = image.resize(
                (int(image.width * ratio), int(image.height * ratio)),
                Image.Resampling.LANCZOS
            )
            logger.info(f"Уменьшено до: {image.size}")

        # 2. Конвертируем в base64 JPEG
        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=85)
        image_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
        logger.info(f"Base64: {len(image_base64)} chars")

        # 3. Выбираем промпт
        prompt = self._select_prompt(model)

        # 4. Формируем запрос (OpenAI-совместимый формат)
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{image_base64}"
                    }
                }
            ]
        }]

        headers = {
            "Authorization": f"Bearer {self._get_api_key(provider)}",
            "Content-Type": "application/json",
        }

        # OpenRouter — дополнительные заголовки
        if provider == "openrouter":
            headers["HTTP-Referer"] = "https://pro-mebel.ru"
            headers["X-Title"] = "PRO Furniture Calculator"

        body = {
            "model": model,
            "messages": messages,
            "temperature": 0.0,              # детерминированный вывод для чертежей
            "max_tokens": 32000 if provider == "deepseek" else 8000,
        }
        if provider == "local":
            # Локальный сервер (unsloth-studio): response_format не поддержан —
            # JSON извлекается через _extract_json. Thinking выключен: иначе
            # reasoning съедает бюджет токенов и засоряет ответ рассуждениями.
            body["chat_template_kwargs"] = {"enable_thinking": False}
        else:
            body["response_format"] = {"type": "json_object"}  # гарантирует валидный JSON на выходе

        # GLM-модели: reasoning_effort только для прямого Z.ai (не через RouterAI)
        if "glm" in model.lower() and provider == "zai":
            body["reasoning_effort"] = "medium"

        # 5. Определяем URL эндпоинта
        url = self._get_api_url(provider, model)

        # 6. Отправляем запрос
        # Таймаут на запрос: локальная 27B считает медленно (до 15 мин),
        # облако обязано ответить за 3 минуты — иначе висим на мёртвом сокете.
        timeout = 900.0 if provider == "local" else 180.0
        response = await client.post(url, headers=headers, json=body, timeout=timeout)
        response.raise_for_status()
        response_data = response.json()

        # 7. Извлекаем текст ответа (с учётом thinking mode)
        msg = response_data["choices"][0]["message"]
        response_text = msg.get("content", "") or msg.get("reasoning_content", "") or ""
        if not response_text:
            raise ValueError(f"Empty response from {model}. Message keys: {list(msg.keys())}")
        logger.info(f"Ответ ({model[:30]}...): {response_text[:400]}...")

        # 8. Парсим JSON
        cleaned_text = self._extract_json(response_text)
        if not cleaned_text or cleaned_text in ('{}', ''):
            raise ValueError(
                f"No JSON found in response. "
                f"First 200 chars: {response_text[:200]}"
            )
        try:
            result_data = json.loads(cleaned_text)
        except json.JSONDecodeError as e:
            logger.error(f"JSON parse error at pos {e.pos}: {cleaned_text[max(0,e.pos-50):e.pos+50]}")
            raise

        # 9. Преобразуем в RecognitionResult
        result = self._parse_result(result_data)

        # 10. Постобработка
        result = self._postprocess_results(result)

        return result

    # -----------------------------------------------------------
    # ВСПОМОГАТЕЛЬНЫЕ МЕТОДЫ
    # -----------------------------------------------------------

    # -----------------------------------------------------------
    # ВЫБОР ПРОВАЙДЕРА ДЛЯ ЕДИНОГО АНАЛИЗА (с фолбэком)
    # -----------------------------------------------------------

    def _unified_targets(self) -> list[tuple]:
        """Порядок (провайдер, модель) для единого анализа чертежа.

        `VISION_PROVIDER` задаёт ПЕРВОГО провайдера, остальные остаются
        резервом — падение облака/локала не обнуляет распознавание.
        Пусто — авто: local → deepseek (routerai отключён решением 20.11).

        Фолбэк особенно важен, когда локальный сервер (192.168.1.133) выключен:
        раньше любой локальный адрес в .env уводил все попытки в мёртвый сокет,
        и до облачных провайдеров дело не доходило.
        """
        # Решение 20.11: routerai убран из цепочки — основная модель deepseek,
        # локальная остаётся только для офлайн-прогонов (если поднята).
        available: list[tuple] = []
        if self.local_llm_url:
            available.append(("local", self.local_vision_model))
        if self.deepseek_key:
            available.append(("deepseek", self.deepseek_model))

        forced = (settings.vision_provider or "").strip().lower()
        if forced in ("local", "deepseek", "routerai"):
            first = [t for t in available if t[0] == forced]
            if first:
                return first + [t for t in available if t[0] != forced]
            logger.warning(
                f"VISION_PROVIDER={forced}, но провайдер не настроен (нет ключа/URL) — "
                "использую авто-порядок"
            )
        return available

    def _unified_body(self, provider: str, model: str, messages: list) -> dict:
        """Тело запроса под конкретного провайдера.

        Различия принципиальные (проверено на альбоме):
        - local (unsloth-studio): response_format не поддержан, thinking
          выключается через chat_template_kwargs, ответ — длинный JSON;
        - deepseek: ОБЯЗАТЕЛЬНО response_format=json_object (иначе reasoning
          съедает весь бюджет и content пуст) и max_tokens 32000 — на
          многоракурсных листах 16000 не хватает (0011 обрывался);
        - routerai/zai: response_format + 8000, как было.
        """
        body = {"model": model, "messages": messages, "temperature": 0.0}
        if provider == "local":
            body["max_tokens"] = 16000
            body["chat_template_kwargs"] = {"enable_thinking": False}
        elif provider == "deepseek":
            body["max_tokens"] = 32000
            body["response_format"] = {"type": "json_object"}
        else:
            body["max_tokens"] = 8000
            body["response_format"] = {"type": "json_object"}
        return body

    async def _unified_request(
        self,
        client: httpx.AsyncClient,
        targets: list[tuple],
        messages: list,
        max_retries: int = 2,
        trace: Any = None,
    ) -> str:
        """Запрос к первому живому провайдеру; возвращает текст ответа.

        Провайдер считается негодным, если запрос упал, вернул не-200 или
        ответ без JSON — тогда пробуем следующего. Если не ответил никто,
        поднимаем последнюю ошибку (её поймает analyze_page).

        Для 429/5xx делаем до `max_retries` повторов с backoff: облачные API
        (DeepSeek) под нагрузкой отдают 503 на серии тяжёлых запросов с
        картинкой и большим max_tokens — без повтора страница молча терялась
        (прогон альбома: 6 из 12 страниц «не распознаны» из-за одного 503).
        """
        last_error: Exception | None = None

        for provider, model in targets:
            body = self._unified_body(provider, model, messages)
            url = self._get_api_url(provider, model)
            headers = {
                "Authorization": f"Bearer {self._get_api_key(provider)}",
                "Content-Type": "application/json",
            }
            # Таймаут на запрос — свой: локальная 27B считает медленно (до 15 мин),
            # облако обязано ответить за 3 минуты, иначе висим на мёртвом сокете.
            request_timeout = 900.0 if provider == "local" else 180.0

            for attempt in range(max_retries + 1):
                api_index = None
                attempt_started = time.perf_counter()
                response_recorded = False
                response = None
                if trace is not None:
                    try:
                        api_index = trace.record_api_request(
                            provider=provider,
                            model=model,
                            url=url,
                            attempt=attempt,
                            body=body,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось записать API-запрос трассы: %s", exc)
                try:
                    response = await client.post(
                        url, headers=headers, json=body, timeout=request_timeout
                    )
                    if response.status_code in _RETRYABLE_STATUSES and attempt < max_retries:
                        delay = _retry_delay(attempt, response)
                        logger.warning(
                            f"🎯 {provider}: HTTP {response.status_code}, повтор "
                            f"{attempt + 1}/{max_retries} через {delay:.0f}с"
                        )
                        if trace is not None and api_index is not None:
                            try:
                                try:
                                    raw_body: Any = response.json()
                                except ValueError:
                                    raw_body = response.text
                                trace.record_api_response(
                                    index=api_index,
                                    provider=provider,
                                    model=model,
                                    status_code=response.status_code,
                                    raw_body=raw_body,
                                    elapsed_s=round(
                                        time.perf_counter() - attempt_started, 4
                                    ),
                                    error=f"HTTP {response.status_code} — повтор",
                                )
                                response_recorded = True
                            except Exception as exc:  # noqa: BLE001
                                logger.warning(
                                    "Не удалось записать retry-ответ трассы: %s", exc
                                )
                        await asyncio.sleep(delay)
                        continue

                    response.raise_for_status()
                    data = response.json()
                    msg = data["choices"][0]["message"]
                    text = msg.get("content", "") or ""
                    if not self._extract_json(text):
                        raise ValueError(
                            f"пустой ответ без JSON (finish_reason="
                            f"{data['choices'][0].get('finish_reason')})"
                        )
                    logger.info(f"🎯 Ответ получен: {provider} ({model})")
                    usage = data.get("usage") or {}
                    if trace is not None and api_index is not None:
                        try:
                            trace.record_api_response(
                                index=api_index,
                                provider=provider,
                                model=model,
                                status_code=response.status_code,
                                raw_body=data,
                                text=text,
                                usage=usage,
                                elapsed_s=round(
                                    time.perf_counter() - attempt_started, 4
                                ),
                            )
                            response_recorded = True
                        except Exception as exc:  # noqa: BLE001
                            logger.warning(
                                "Не удалось записать ответ API трассы: %s", exc
                            )
                    if usage:
                        logger.info(
                            "🎯 AI usage: prompt=%s completion=%s total=%s prompt_version=%s",
                            usage.get("prompt_tokens"),
                            usage.get("completion_tokens"),
                            usage.get("total_tokens"),
                            PROMPT_VERSION,
                        )
                    return text

                except Exception as e:  # noqa: BLE001
                    last_error = e
                    if (
                        trace is not None
                        and api_index is not None
                        and not response_recorded
                    ):
                        try:
                            trace.record_api_response(
                                index=api_index,
                                provider=provider,
                                model=model,
                                status_code=(
                                    response.status_code
                                    if response is not None
                                    else None
                                ),
                                raw_body=(
                                    response.text
                                    if response is not None
                                    else None
                                ),
                                elapsed_s=round(
                                    time.perf_counter() - attempt_started, 4
                                ),
                                error=f"{type(e).__name__}: {str(e)[:500]}",
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning(
                                "Не удалось записать ошибку API трассы: %s", exc
                            )
                    retryable = _is_retryable_error(e)
                    if retryable and attempt < max_retries:
                        delay = _retry_delay(attempt)
                        logger.warning(
                            f"🎯 {provider}: {type(e).__name__}: {str(e)[:120]} — "
                            f"повтор {attempt + 1}/{max_retries} через {delay:.0f}с"
                        )
                        await asyncio.sleep(delay)
                        continue

                    logger.warning(
                        f"🎯 {provider} ({model}) не дал ответа: "
                        f"{type(e).__name__}: {str(e)[:200]}"
                    )
                    break

        raise last_error or RuntimeError("ни один vision-провайдер не ответил")

    def _detect_provider(self, model: str) -> str:
        """Определить провайдера по имени модели."""
        # Локальный сервер — проверка ПЕРВАЯ: имя содержит "qwen",
        # иначе модель ошибочно ушла бы в RouterAI
        if self.local_llm_url and model == self.local_vision_model:
            return "local"
        if "deepseek" in model.lower():
            return "deepseek"
        if "glm" in model.lower() and "z-ai" not in model.lower():
            return "zai"      # GLM без префикса → Z.ai
        if "z-ai" in model.lower():
            return "routerai"  # z-ai/glm-* → RouterAI.ru (агрегатор)
        if "qwen" in model.lower() or "google" in model.lower() or "gemini" in model.lower():
            return "routerai"  # Qwen, Gemini → RouterAI.ru
        return "zai"  # по умолчанию

    def _get_api_key(self, provider: str) -> str:
        """Получить API ключ для провайдера."""
        if provider == "local":
            return self.local_llm_key or ""
        if provider == "deepseek":
            return self.deepseek_key or ""
        if provider == "zai":
            return self.zai_key or ""
        elif provider == "routerai":
            return self.routerai_key or self.zai_key or ""
        elif provider == "openrouter":
            return self.openrouter_key or self.routerai_key or ""
        return self.zai_key or self.routerai_key or ""

    def _get_api_url(self, provider: str, model: str) -> str:
        """Получить URL эндпоинта."""
        if provider == "local":
            return f"{self.local_llm_url}/chat/completions"
        if provider == "deepseek":
            return self.deepseek_url
        if provider == "zai":
            return "https://api.z.ai/api/paas/v4/chat/completions"
        elif provider == "routerai":
            return self.routerai_url  # https://routerai.ru/api/v1/chat/completions
        elif provider == "openrouter":
            return "https://openrouter.ai/api/v1/chat/completions"
        return self.api_url

    def _select_prompt(self, model: str) -> str:
        """Выбрать промпт. Все модели используют унифицированный промпт."""
        return UNIFIED_PROMPT

    def _extract_json(self, text: str) -> str:
        """
        Извлечь JSON из ответа модели.
        GLM-4.6V выводит reasoning перед JSON — ищем JSON с конца текста.
        """
        import re

        cleaned = text.strip()

        # 1. Ищем ```json ``` блок (приоритет)
        match = re.search(r'```json\s*(.*?)\s*```', cleaned, re.DOTALL)
        if match:
            cleaned = match.group(1).strip()
            logger.debug("Found JSON in ```json block")
            return self._fix_json_syntax(cleaned)

        # 2. Ищем с КОНЦА: GLM-4.6V пишет reasoning, потом JSON
        #    Идём справа налево, отслеживая скобки
        depth = 0
        json_end = len(cleaned)
        json_start = -1

        for i in range(len(cleaned) - 1, -1, -1):
            ch = cleaned[i]
            if ch == '}':
                depth += 1
                if depth == 1 and json_end == len(cleaned):
                    json_end = i + 1
            elif ch == '{':
                depth -= 1
                if depth == 0:
                    json_start = i
                    break

        if json_start >= 0 and json_end > json_start:
            candidate = cleaned[json_start:json_end]
            if '"modules"' in candidate or "'modules'" in candidate:
                logger.debug(f"Found JSON with modules at end ({len(candidate)} chars)")
                return self._fix_json_syntax(candidate)

        # 3. Fallback: просто ищем любой JSON с "modules"
        for candidate in re.findall(r'\{[^{}]*"modules"[^{}]*\}', cleaned):
            logger.debug("Found modules-JSON via regex")
            return self._fix_json_syntax(candidate)

        # 4. Последняя попытка: от первой { до последней }
        json_start = cleaned.find('{')
        json_end = cleaned.rfind('}') + 1
        if json_start >= 0 and json_end > json_start:
            logger.debug("Fallback: first { to last }")
            return self._fix_json_syntax(cleaned[json_start:json_end])

        return cleaned

    def _fix_json_syntax(self, json_str: str) -> str:
        """Починить JS-стиль JSON: ключи без кавычек, trailing commas."""
        import re
        # Ключи без кавычек: {key: val} → {"key": val}
        json_str = re.sub(
            r'([{,]\s*)([a-zA-Z_][a-zA-Z0-9_]*)\s*:',
            r'\1"\2":',
            json_str
        )
        # Trailing commas
        json_str = re.sub(r',\s*}', '}', json_str)
        json_str = re.sub(r',\s*]', ']', json_str)
        return json_str

    def _parse_result(self, data: dict[str, Any]) -> RecognitionResult:
        """Преобразовать JSON-ответ модели в RecognitionResult."""
        modules = []

        for module_data in data.get("modules", []):
            try:
                module_type = module_data.get("type", "lower_base")
                w = module_data.get("width", 0)
                d = module_data.get("depth", 0)

                is_corner = (
                    module_type == "corner"
                    or module_data.get("is_corner", False)
                    or (module_type in ("lower_base", "upper_base")
                        and w == d and w in (600, 900, 1000))
                )

                bbox = None
                if "bbox" in module_data:
                    bbox = module_data["bbox"]
                elif all(k in module_data for k in ("x", "y", "w", "h")):
                    bbox = {
                        "x": module_data["x"], "y": module_data["y"],
                        "w": module_data["w"], "h": module_data["h"]
                    }

                module = RecognizedModule(
                    type="corner" if is_corner else module_type,
                    width=int(w) if w else 0,
                    depth=int(d) if d else 0,
                    height=int(module_data.get("height", 0)),
                    quantity=module_data.get("quantity", 1),
                    has_glass=module_data.get("has_glass", False),
                    facades=module_data.get("facades"),
                    drawers=module_data.get("drawers"),
                    shelves=module_data.get("shelves", 0),
                    niches=module_data.get("niches"),
                    materials=list(module_data.get("materials") or []),
                    depth_source=str(
                        module_data.get("depth_source") or "unknown"
                    ),
                    uncertain_fields=list(
                        module_data.get("uncertain_fields") or []
                    ),
                    is_corner=is_corner,
                    bbox=bbox,
                )

                # Валидация размеров — отсеиваем мусорные модули
                is_valid, reason = _validate_module(module)
                if not is_valid:
                    logger.warning(f"⚠️ Пропущен модуль: {reason}, data={module_data}")
                    continue

                modules.append(module)
            except (KeyError, ValueError, TypeError) as e:
                logger.warning(f"Parse error for module: {e}, data={module_data}")

        return RecognitionResult(
            modules=modules,
            confidence=data.get("confidence", "low"),
            notes=data.get("notes"),
            zone_type=data.get("zone_type"),
            materials_mentioned=data.get("materials", []),
        )

    def _postprocess_results(self, result: RecognitionResult) -> RecognitionResult:
        """Постобработка: убираем дубликаты, фиксим ошибки классификации, сливаем раздробленные модули."""
        if not result.modules:
            return result

        logger.info(
            f"Pre-process ({len(result.modules)}): "
            f"{[f'{m.type} {m.width}×{m.depth}×{m.height}' for m in result.modules]}"
        )

        corners = []
        regular = []

        for module in result.modules:
            if module.is_corner or module.type == "corner":
                if module.width == module.depth and module.width in (600, 900, 1000):
                    corners.append(module)
                else:
                    module.type = "upper_base"
                    module.is_corner = False
                    regular.append(module)
                    logger.warning(f"Non-square corner {module.width}×{module.depth} → upper_base")
            else:
                regular.append(module)

        # Дедупликация угловых
        unique_corners = {}
        for c in corners:
            key = f"{c.width}_{c.depth}"
            if key in unique_corners:
                # P2-05: одинаковые угловые не выбрасываем — суммируем
                # количество, иначе терялся второй угловой модуль.
                unique_corners[key].quantity += max(c.quantity, 1)
            else:
                unique_corners[key] = c

        processed = list(unique_corners.values())

        # ── СЛИЯНИЕ РАЗДРОБЛЕННЫХ МОДУЛЕЙ ──
        # Если два соседних модуля одного типа, высоты и глубины
        # и их суммарная ширина ≤ 1200мм → это ОДИН корпус с несколькими фасадами
        merged_regular = _merge_adjacent_modules(regular)
        processed.extend(merged_regular)

        logger.info(f"Post-process: {len(result.modules)} → {len(processed)}")

        # P2-06: предупреждения модулей (коррекция ширины) — в общие notes.
        module_notes = [m.notes for m in processed if getattr(m, "notes", None)]
        notes = result.notes
        if module_notes:
            joined = "; ".join(dict.fromkeys(module_notes))
            notes = f"{notes}\n{joined}" if notes else joined

        return RecognitionResult(
            modules=processed,
            confidence=result.confidence,
            notes=notes,
            zone_type=result.zone_type,
            materials_mentioned=result.materials_mentioned,
        )


def facades_to_modules(
    facades: list[FacadeData],
    zone_type: str | None = None,
) -> list[RecognizedModule]:
    """
    Сконвертировать список фасадов в список модулей для расчёта материалов.

    Эвристика:
    - Фасады с одинаковой зоной и близкой высотой (±50мм) группируются в модули
    - Пеналы: каждый фасад = 1 модуль (высокий)
    - Нижние/верхние: фасады одинаковой высоты = отдельные модули
    - Угловые фасады = corner-модуль
    - Валидация: размеры вне реалистичных диапазонов → стандартные
    """
    # Реалистичные диапазоны (гиганты/лилипуты → стандарт)
    VALID_SIZE = {
        "lower": {"width": (250, 1200), "height": (700, 900), "std_w": 600, "std_h": 716, "depth": 560},
        "upper": {"width": (250, 1200), "height": (500, 800), "std_w": 600, "std_h": 596, "depth": 320},
        "penal": {"width": (250, 1200), "height": (1800, 2800), "std_w": 600, "std_h": 2500, "depth": 560},
    }

    modules = []

    # Группируем по zone
    by_zone = {}
    for f in facades:
        by_zone.setdefault(f.zone, []).append(f)

    for zone, zone_facades in by_zone.items():
        limits = VALID_SIZE.get(zone)
        if not limits:
            continue

        if zone == "penal":
            for f in zone_facades:
                w = f.width_mm if limits["width"][0] <= f.width_mm <= limits["width"][1] else limits["std_w"]
                h = f.height_mm if limits["height"][0] <= f.height_mm <= limits["height"][1] else limits["std_h"]
                modules.append(RecognizedModule(
                    type="penal", width=w, depth=limits["depth"], height=h,
                    quantity=1, facades={"count": 1, "type": "doors"}, shelves=0, is_corner=False,
                ))

        elif any(f.is_corner for f in zone_facades):
            corner_f = next((f for f in zone_facades if f.is_corner), zone_facades[0])
            w = corner_f.width_mm if limits["width"][0] <= corner_f.width_mm <= limits["width"][1] else limits["std_w"]
            h = corner_f.height_mm if limits["height"][0] <= corner_f.height_mm <= limits["height"][1] else limits["std_h"]
            modules.append(RecognizedModule(
                type="corner", width=w, depth=w, height=h,
                quantity=1, facades={"count": 1, "type": "doors"}, shelves=0, is_corner=True,
            ))
            other = [f for f in zone_facades if not f.is_corner]
            for f in other:
                w = f.width_mm if limits["width"][0] <= f.width_mm <= limits["width"][1] else limits["std_w"]
                h = f.height_mm if limits["height"][0] <= f.height_mm <= limits["height"][1] else limits["std_h"]
                mod_type = "lower_base" if zone == "lower" else "upper_base"
                modules.append(RecognizedModule(
                    type=mod_type, width=w, depth=limits["depth"], height=h,
                    quantity=1, facades={"count": 1, "type": "doors"}, shelves=1, is_corner=False,
                ))

        else:
            height_groups = {}
            for f in zone_facades:
                h_key = round(f.height_mm / 50) * 50
                height_groups.setdefault(h_key, []).append(f)

            for h_key, group in height_groups.items():
                mod_type = "lower_base" if zone == "lower" else "upper_base"
                for f in group:
                    w = f.width_mm if limits["width"][0] <= f.width_mm <= limits["width"][1] else limits["std_w"]
                    h = f.height_mm if limits["height"][0] <= f.height_mm <= limits["height"][1] else limits["std_h"]
                    modules.append(RecognizedModule(
                        type=mod_type, width=w, depth=limits["depth"], height=h,
                        quantity=1, facades={"count": 1, "type": "doors"}, shelves=1, is_corner=False,
                    ))

    return modules


# ================================================================
# ГЛОБАЛЬНЫЙ ЭКЗЕМПЛЯР
# ================================================================

_analyzer: GeminiImageAnalyzer | None = None


def get_analyzer() -> GeminiImageAnalyzer:
    global _analyzer
    if _analyzer is None:
        _analyzer = GeminiImageAnalyzer()
    return _analyzer
