"""
OCR-заземление чисел размерных линий.

Проблема: локальная vision-модель (orcarouter/Qwen3.8-27B-Uncensored-GGUF)
при temperature=0 даёт РАЗНЫЕ значения габарита на один и тот же чертёж
(стр. 0011: 1581↔2581, стр. 0004: 1830↔3000). OCR цифр стабильнее,
поэтому числа с размерных линий читает OCR и они становятся ground truth
для total_width_mm (приоритет над ответом модели).

Источники (по приоритету):
1. Локальный Tesseract (pytesseract + tesseract.exe) — image_to_data с bbox.
2. Облачный GLM-OCR (Z.ai layout_parsing) — по образцу app/services/pdf_parser.py:
   в ответе layout_details содержатся распознанные текстовые элементы
   с bbox_2d, плюс prompt просит JSON-перечисление чисел в md_results.

Все бинарные/сетевые зависимости опциональны: при отсутствии tesseract/
pytesseract И недоступности GLM-OCR модуль возвращает [] и логирует WARNING
один раз — конвейер работает как раньше (габарит из ответа VLM).
"""

import base64
import io
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# Диапазон правдоподобных габаритов мебели, мм
MIN_DIM_MM = 200
MAX_DIM_MM = 8000

GLM_OCR_API_URL = "https://api.z.ai/api/paas/v4/layout_parsing"

# Запрос к GLM-OCR: перечислить все числа с положением в долях изображения.
# layout_details даёт точные bbox, prompt-JSON — запасной источник позиций.
GLM_PROMPT = (
    "Перечисли ВСЕ числа на чертеже (размеры с размерных линий и габариты, "
    "кроме номеров страниц и дат). Для каждого числа укажи положение центра "
    "(x, y) и размер области (w, h) в долях изображения от 0 до 1. "
    'Верни ТОЛЬКО JSON: {"numbers": [{"value": 1581, "x": 0.5, "y": 0.85, '
    '"w": 0.12, "h": 0.03}]}'
)

# Один WARNING на процесс: OCR недоступен — работаем как раньше
_warned = False
_tesseract_checked: bool | None = None
_client: httpx.AsyncClient | None = None
# Circuit breaker: после сбоя GLM-OCR не дёргаем сеть 10 минут
# (иначе ReadTimeout по 180 c на каждую страницу при мёртвом API)
_glm_dead_until: float = 0.0


# ================================================================
# ПУБЛИЧНОЕ API
# ================================================================

async def extract_dimension_numbers(image_path: str | Path) -> list[dict]:
    """
    Извлечь числа-кандидаты габаритов с изображения чертежа.

    Возвращает список {"value": int, "x": float, "y": float, "w": float,
    "h": float} в НОРМАЛИЗОВАННЫХ координатах 0..1 от размеров изображения.
    Только числа в диапазоне 200..8000 мм.

    Порядок источников: локальный Tesseract → облачный GLM-OCR.
    При недоступности обоих возвращает [] и логирует WARNING один раз.
    """
    path = Path(image_path)
    if not path.exists():
        logger.warning(f"🔤 OCR: файл не найден: {path}")
        return []

    img_w, img_h = _image_size(path)

    candidates: list[dict] = []
    if _tesseract_available():
        candidates = _extract_tesseract(path, img_w, img_h)
    if not candidates:
        candidates = await _extract_glm(path, img_w, img_h)

    if not candidates:
        _warn_once(
            "🔤 OCR размеров недоступен (нет tesseract/pytesseract и GLM-OCR) — "
            "габарит берётся из ответа VLM, как раньше"
        )
    return candidates


def select_total_width(
    candidates: list[dict],
    vlm_width: int | None,
) -> tuple[int | None, float]:
    """
    Выбор числа-габарита из OCR-кандидатов (чистая функция, без сети).

    Правила:
    (а) если vlm_width задан (>0): среди кандидатов в пределах ±10% от
        vlm_width берётся самый правдоподобный как «цифра размерной линии»
        (см. `_dim_line_quality`: центральность, ширина строки, низ листа,
        повтор числа). Confidence учитывает и близость к vlm_width, и
        качество кандидата; слабое число (вертикальный/угловой размер) рядом
        с ответом модели не принимается — оно исключается из пула.
    (б) если vlm_width отсутствует ИЛИ близких кандидатов нет / все слабые:
        выбирается КРУПНЕЙШЕЕ число (габарит обычно крупнее всех деталей),
        confidence растёт с доминированием над вторым по величине.

    Именно значение, а не позиция, решает в (б): настоящий габарит может
    стоять не по центру листа (стр. 0011 — шкаф слева). Гейт качества
    работает только там, где есть близкое к модели число, — чтобы не
    доверять краевому вертикальному размеру, случайно близкому по значению.

    Returns:
        (значение_мм, confidence 0..1) или (None, 0) если кандидатов нет.
    """
    if not candidates:
        return None, 0.0

    valid: list[dict] = []
    for c in candidates:
        if isinstance(c, dict):
            cc = _as_candidate(c)
            if cc is not None:
                valid.append(cc)
    if not valid:
        return None, 0.0

    # Глубина корпуса (600/560/320/350) — частая цифра на чертеже и на
    # 3D-визуализации. Если на листе есть крупный размер (>= 1000 мм), то
    # глубина не может быть габаритом: иначе 600 «побеждает» ширину 2400.
    if any(c["value"] >= 1000 for c in valid):
        valid = [
            c for c in valid
            if not (c["value"] < 800 and _is_depth_like(c["value"]))
        ]
        if not valid:
            return None, 0.0

    has_vlm = isinstance(vlm_width, (int, float)) and vlm_width > 0

    # Повтор одного и того же числа на листе — признак настоящего габарита
    value_counts: dict = {}
    for c in valid:
        value_counts[c["value"]] = value_counts.get(c["value"], 0) + 1
    quality = {
        id(c): _dim_line_quality(c, value_counts[c["value"]]) for c in valid
    }
    best_quality = max(quality.values())

    if has_vlm:
        # (а) OCR-число в пределах ±10% от ответа модели — согласие VLM+OCR.
        # Близость по ЗНАЧЕНИЮ важнее позиции (число габарита может быть не по
        # центру, напр. стр. 0011 — шкаф слева листа).
        near = [c for c in valid if abs(c["value"] - vlm_width) <= vlm_width * 0.10]
        if near:
            best_near = max(
                near,
                key=lambda c: (quality[id(c)], -abs(c["value"] - vlm_width)),
            )
            q_near = quality[id(best_near)]
            # Слабое число (у края/вертикальная цифра) не может подтверждать
            # габарит, если рядом есть заметно более правдоподобная цифра.
            if q_near >= 0.5 * best_quality:
                rel = abs(best_near["value"] - vlm_width) / float(vlm_width)
                proximity = max(0.0, 1.0 - rel / 0.10)
                confidence = (0.70 + 0.25 * proximity) * (0.60 + 0.40 * q_near)
                return best_near["value"], round(min(0.95, confidence), 3)

            # Исключаем слабые «соседи» модели из пула — иначе ветка (б)
            # выберет их как самое крупное число (кверк: 2490 бьёт 1581).
            weak_values = {
                c["value"] for c in near if quality[id(c)] < 0.5 * best_quality
            }
            pool = [c for c in valid if c["value"] not in weak_values]
            if not pool:
                # Слабое единственное число — отдаём его, но с низким
                # доверием: вызывающий код не станет заменять габарит модели.
                return best_near["value"], round(min(0.69, 0.35 + 0.35 * q_near), 3)
            return _largest_with_dominance(pool, quality)

    # (б) vlm отсутствует или рядом с ним нет правдоподобного OCR-числа:
    # габарит по ширине — обычно КРУПНЕЙШЕЕ число на чертеже. Confidence растёт
    # с доминированием над вторым по величине числом.
    # (Ограничение: у высоких изделий высота может быть больше ширины — но сюда
    # попадаем только когда модель уже дала ширину без OCR-подтверждения.)
    return _largest_with_dominance(valid, quality)


DEPTH_LIKE_MM = (300, 320, 350, 560, 580, 600, 620)


def _is_depth_like(value: float) -> bool:
    """Похоже ли число на глубину корпуса, а не на габарит по ширине."""
    return any(abs(value - depth) <= 30 for depth in DEPTH_LIKE_MM)


def _dim_line_quality(c: dict, duplicates: int = 1) -> float:
    """Похожесть кандидата на цифру РАЗМЕРНОЙ ЛИНИИ габарита (0..1).

    Компоненты (веса):
      0.50 — центральность по горизонтали (габарит обычно в центре листа,
             вертикальный размер — у края);
      0.25 — ширина строки (у габарита она длиннее, чем у мелкой детали);
      0.15 — нижняя половина листа (размерные линии габарита там);
      0.10 — повтор числа на листе (габарит указан дважды: план + развёртка).
    """
    centrality = 1.0 - min(1.0, abs(c["x"] - 0.5) / 0.5)
    width = min(1.0, max(0.0, c["w"]) / 0.06)
    vertical = 1.0 if c["y"] >= 0.30 else max(0.0, c["y"] / 0.30)
    dup = 1.0 if duplicates >= 2 else 0.0
    return round(0.50 * centrality + 0.25 * width + 0.15 * vertical + 0.10 * dup, 3)


def _largest_with_dominance(
    candidates: list[dict],
    quality: dict[int, float] | None = None,
) -> tuple[int | None, float]:
    """Лучший кандидат по признакам размерной линии, не просто максимум."""
    if not candidates:
        return None, 0.0
    # Малые числа (толщины, зазоры) не могут быть габаритом, если рядом есть
    # крупное число. Но для узкого изделия <1000 оставляем единственное.
    if any(c["value"] >= 1000 for c in candidates):
        candidates = [c for c in candidates if c["value"] >= 1000]
    quality = quality or {}
    best = max(
        candidates,
        key=lambda c: (quality.get(id(c), 0.0), c["value"]),
    )
    others = [c["value"] for c in candidates if c["value"] != best["value"]]
    second = max(others) if others else 0
    dominance = (best["value"] - second) / best["value"] if second else 0.5
    confidence = round(min(0.95, 0.55 + 0.45 * min(1.0, dominance / 0.30)), 3)
    return best["value"], confidence


def parse_glm_dimensions(
    payload: Any,
    image_width: int | None = None,
    image_height: int | None = None,
) -> list[dict]:
    """
    Устойчивый парсер ответа GLM-OCR (layout_parsing) → кандидаты чисел.

    Источники позиций (по приоритету):
    1. layout_details — распознанные элементы с bbox_2d (настоящие
       OCR-координаты каждого числа).
    2. md_results — JSON-перечисление чисел из prompt (допускается
       markdown-обёртка ```json ... ```), затем простой regex-фолбэк
       по тексту с примерным положением.

    Возвращает НОРМАЛИЗОВАННЫЕ кандидаты {"value", "x", "y", "w", "h"}
    (0..1, value в 200..8000). Чистая функция — тестируется без сети.
    """
    if not isinstance(payload, dict):
        return []

    candidates: list[dict] = []
    layout = payload.get("layout_details")
    if isinstance(layout, list) and layout:
        page_sizes = _page_sizes(payload)
        candidates = _from_layout_details(layout, page_sizes, image_width, image_height)

    if not candidates:
        text = payload.get("md_results") or ""
        candidates = _from_md_text(text, image_width, image_height)

    out: list[dict] = []
    seen = set()
    for c in candidates:
        n = _norm_candidate(
            c.get("value"), c.get("x"), c.get("y"), c.get("w"), c.get("h"),
            image_width, image_height,
        )
        if n is None:
            continue
        key = (n["value"], round(n["x"], 3), round(n["y"], 3))
        if key in seen:
            continue
        seen.add(key)
        out.append(n)
    return out


# ================================================================
# ЛОКАЛЬНЫЙ TESSERACT
# ================================================================

def _configure_tesseract_cmd() -> None:
    """Прописать tesseract.exe явно, если его нет в PATH (Windows winget-установка)."""
    try:
        import pytesseract
    except Exception:  # noqa: BLE001
        return
    exe = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if exe.exists():
        pytesseract.pytesseract.tesseract_cmd = str(exe)


def _tesseract_available() -> bool:
    """Tesseract + pytesseract доступны? (проверяется один раз)."""
    global _tesseract_checked
    if _tesseract_checked is None:
        try:
            import pytesseract
            _configure_tesseract_cmd()
            pytesseract.get_tesseract_version()
            _tesseract_checked = True
        except Exception:  # noqa: BLE001
            _tesseract_checked = False
    return _tesseract_checked


def _prepared_variants(image):
    """Варианты предобработки для Tesseract.

    Размерные числа на 3D-визуализациях пишут серым тонким шрифтом по фактурной
    стене — в исходном виде Tesseract их не видит (на листе `shema_kx_13` из
    семи чисел не нашлось ни одного >= 1000). Поэтому читаем несколько версий:
    исходник, повышенный контраст и увеличенную копию.
    """
    from PIL import Image, ImageFilter, ImageOps

    yield "original", image

    try:
        gray = ImageOps.autocontrast(image.convert("L"), cutoff=2)
        sharp = gray.filter(ImageFilter.SHARPEN)
        yield "contrast", sharp

        big = sharp.resize((gray.width * 2, gray.height * 2), Image.LANCZOS)
        yield "contrast_x2", big
    except Exception:
        logger.debug("dim_ocr: предобработка не удалась", exc_info=True)


def _extract_tesseract(
    path: Path,
    img_w: int | None,
    img_h: int | None,
) -> list[dict]:
    """Числа через pytesseract image_to_data (bbox каждого слова)."""
    try:
        import pytesseract
        from PIL import Image
    except Exception:  # noqa: BLE001
        return []
    _configure_tesseract_cmd()
    try:
        image = Image.open(path)
    except Exception:  # noqa: BLE001
        return []

    raw: list[tuple[int, float, float, float, float]] = []
    seen = set()
    # psm 6 — «строки чисел»; psm 11 — разреженный текст (запасной)
    for variant_name, variant in _prepared_variants(image):
        scale_x = (img_w or image.width) / float(variant.width or 1)
        scale_y = (img_h or image.height) / float(variant.height or 1)
        for psm in ("6", "11"):
            try:
                data = pytesseract.image_to_data(
                    variant,
                    output_type=pytesseract.Output.DICT,
                    config=f"--psm {psm} -c tessedit_char_whitelist=0123456789.",
                )
            except Exception:
                logger.debug("dim_ocr: image_to_data не удался", exc_info=True)
                continue
            rows = len(data.get("text") or [])
            for i in range(rows):
                text = data["text"][i] or ""
                try:
                    conf = float(data["conf"][i])
                except (TypeError, ValueError, IndexError):
                    conf = -1.0
                if conf < 40:
                    continue
                try:
                    x = float(data["left"][i]) * scale_x
                    y = float(data["top"][i]) * scale_y
                    w = float(data["width"][i]) * scale_x
                    h = float(data["height"][i]) * scale_y
                except (TypeError, ValueError, IndexError):
                    continue
                for value in _int_groups(text):
                    key = (value, round(x / 20), round(y / 20))
                    if key in seen:
                        continue
                    seen.add(key)
                    raw.append((value, x, y, w, h))

    out: list[dict] = []
    for value, x, y, w, h in raw:
        n = _norm_candidate(value, x, y, w, h, img_w, img_h)
        if n is not None:
            out.append(n)
    return out


# ================================================================
# ОБЛАЧНЫЙ GLM-OCR (Z.ai)
# ================================================================

async def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(180.0))
    return _client


async def _extract_glm(
    path: Path,
    img_w: int | None,
    img_h: int | None,
) -> list[dict]:
    """Числа через GLM-OCR layout_parsing (по образцу pdf_parser)."""
    global _glm_dead_until
    api_key = settings.zai_api_key or settings.openrouter_api_key
    if not api_key:
        _warn_once("🔤 OCR размеров: GLM-OCR недоступен — нет ZAI_API_KEY")
        return []
    if time.monotonic() < _glm_dead_until:
        return []  # недавно упал — не тратим время на повторные попытки

    try:
        client = await _get_client()
        data_url = _to_data_url(path)
        payload = await _glm_request(client, api_key, data_url)
        candidates = parse_glm_dimensions(payload, img_w, img_h)
        if candidates:
            values = [c["value"] for c in candidates[:15]]
            logger.info(f"🔤 OCR (GLM): {len(candidates)} чисел-кандидатов: {values}")
        else:
            logger.info("🔤 OCR (GLM): чисел не найдено")
        return candidates
    except httpx.HTTPStatusError as e:
        detail = ""
        try:
            detail = (e.response.text or "")[:160]
        except Exception:
            logger.debug("dim_ocr: не удалось прочитать тело HTTP-ошибки", exc_info=True)
        _glm_dead_until = time.monotonic() + 600.0
        _warn_once(
            f"🔤 OCR размеров: GLM-OCR HTTP {e.response.status_code}: {detail}"
        )
        return []
    except Exception as e:  # noqa: BLE001
        _glm_dead_until = time.monotonic() + 600.0
        _warn_once(f"🔤 OCR размеров: GLM-OCR недоступен ({type(e).__name__}: {e})")
        return []


async def _glm_request(
    client: httpx.AsyncClient,
    api_key: str,
    data_url: str,
) -> dict:
    """POST layout_parsing; если prompt не поддержан (400) — без prompt."""
    for body in (
        {"model": "glm-ocr", "file": data_url, "prompt": GLM_PROMPT},
        {"model": "glm-ocr", "file": data_url},
    ):
        try:
            response = await client.post(
                GLM_OCR_API_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            if "prompt" in body and e.response.status_code == 400:
                continue  # возможно, prompt не поддержан — пробуем без него
            raise
    raise RuntimeError("GLM-OCR request failed")


def _to_data_url(path: Path) -> str:
    """Изображение → data URL. Большие сканы уменьшаются до 1600px:
    GLM-OCR работает заметно быстрее, а bbox в ответе нормализованы
    (0..1), поэтому масштаб не влияет на координаты."""
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    elif data[:3] == b"\xff\xd8\xff":
        mime = "image/jpeg"
    else:
        ext = path.suffix.lower().lstrip(".")
        mime = "image/" + (ext if ext in ("png", "jpg", "jpeg", "webp") else "jpeg")

    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        max_side = max(img.width, img.height)
        if max_side > 1600:
            ratio = 1600 / max_side
            img = img.resize(
                (int(img.width * ratio), int(img.height * ratio)),
                Image.Resampling.LANCZOS,
            )
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            data = buf.getvalue()
            mime = "image/jpeg"
    except Exception:
        logger.debug("dim_ocr: не удалось подготовить изображение — шлём оригинал", exc_info=True)

    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


# ================================================================
# ПАРСИНГ ОТВЕТА GLM-OCR
# ================================================================

def _page_sizes(payload: dict) -> list[tuple[int | None, int | None]]:
    sizes: list[tuple[int | None, int | None]] = []
    data_info = payload.get("data_info") or {}
    for page in data_info.get("pages") or []:
        if isinstance(page, dict):
            sizes.append((page.get("width"), page.get("height")))
    return sizes


def _from_layout_details(
    layout: list,
    page_sizes: list[tuple[int | None, int | None]],
    img_w: int | None,
    img_h: int | None,
) -> list[dict]:
    """Элементы layout_details: content + bbox_2d каждого числа."""
    out: list[dict] = []
    # один page-список элементов либо список страниц
    pages = [layout] if (layout and isinstance(layout[0], dict)) else layout
    for page_idx, page in enumerate(pages):
        if not isinstance(page, list):
            continue
        page_w, page_h = (
            page_sizes[page_idx] if page_idx < len(page_sizes) else (None, None)
        )
        for el in page:
            if not isinstance(el, dict):
                continue
            content = str(el.get("content") or "")
            bbox = el.get("bbox_2d")
            if not content or not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
                continue
            pw = el.get("width") or page_w
            ph = el.get("height") or page_h
            x, y, w, h = _bbox_to_xywh(bbox, pw, ph, img_w, img_h)
            for value in _int_groups(content):
                out.append({"value": value, "x": x, "y": y, "w": w, "h": h})
    return out


def _bbox_to_xywh(
    bbox,
    page_w: int | None,
    page_h: int | None,
    img_w: int | None,
    img_h: int | None,
) -> tuple[float | None, float | None, float | None, float | None]:
    """bbox [x0,y0,x1,y1] (или [x,y,w,h]) → (x, y, w, h) в долях 0..1."""
    try:
        a, b, c, d = (float(v) for v in bbox[:4])
    except (TypeError, ValueError):
        return None, None, None, None

    def to01(v: float, dim: int | None) -> float | None:
        if dim and v > 1.0:
            v = v / dim
        elif v > 1.0 and v <= 100.0:
            v = v / 100.0  # проценты
        return max(0.0, min(1.0, v))

    a, b, c, d = to01(a, page_w or img_w), to01(b, page_h or img_h), \
        to01(c, page_w or img_w), to01(d, page_h or img_h)
    if c > a and d > b:
        return a, b, c - a, d - b
    # интерпретация [x, y, w, h]
    return a, b, min(1.0, c), min(1.0, d)


def _from_md_text(
    text: str,
    img_w: int | None,
    img_h: int | None,
) -> list[dict]:
    """Числа из md_results: JSON из prompt (устойчиво) → regex-фолбэк."""
    out: list[dict] = []
    obj = _extract_json_object(text)
    if obj is not None:
        entries = _json_number_entries(obj)
        if entries:
            for e in entries:
                value = _to_int(_first_key(e, ("value", "number", "num", "v", "digit")))
                if value is None:
                    continue
                out.append({
                    "value": value,
                    "x": _to_float(_first_key(e, ("x", "cx", "center_x"))),
                    "y": _to_float(_first_key(e, ("y", "cy", "center_y"))),
                    "w": _to_float(_first_key(e, ("w", "width"))),
                    "h": _to_float(_first_key(e, ("h", "height"))),
                })
            return out
    # фолбэк: все числа из текста без точных позиций (примерное положение)
    for value in _int_groups(text):
        out.append({"value": value, "x": None, "y": None, "w": None, "h": None})
    return out


def _extract_json_object(text: str) -> Any | None:
    """Устойчивое извлечение JSON из ответа модели (markdown-обёртка и проза)."""
    if not text:
        return None
    t = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.DOTALL)
    if fence:
        t = fence.group(1).strip()
    try:
        return json.loads(t)
    except Exception:
        logger.debug("dim_ocr: JSON не распарсился целиком, ищем фрагмент", exc_info=True)
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = t.find(open_ch)
        if start == -1:
            continue
        depth = 0
        for i in range(start, len(t)):
            ch = t[i]
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[start:i + 1])
                    except Exception:  # noqa: BLE001
                        break
        end = t.rfind(close_ch)
        if end > start:
            try:
                return json.loads(t[start:end + 1])
            except Exception:
                logger.debug("dim_ocr: фрагмент JSON не распарсился", exc_info=True)
    return None


_NUMBER_LIST_KEYS = (
    "numbers", "items", "results", "data", "nums", "values",
    "dimensions", "entries", "dimension_values",
)


def _json_number_entries(obj: Any) -> list[dict]:
    """Найти список записей чисел в произвольном JSON-объекте."""
    if isinstance(obj, list):
        return [e for e in obj if isinstance(e, dict)]
    if not isinstance(obj, dict):
        return []
    for key in _NUMBER_LIST_KEYS:
        val = obj.get(key)
        if isinstance(val, list):
            entries = [e for e in val if isinstance(e, dict)]
            if entries:
                return entries
    for val in obj.values():
        if isinstance(val, dict):
            entries = _json_number_entries(val)
            if entries:
                return entries
    if any(k in obj for k in ("value", "number", "num")):
        return [obj]
    return []


# ================================================================
# УТИЛИТЫ
# ================================================================

def _image_size(path: Path) -> tuple[int | None, int | None]:
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001
        return None, None
    try:
        with Image.open(path) as img:
            return img.width, img.height
    except Exception:  # noqa: BLE001
        return None, None


def _as_candidate(c: dict) -> dict | None:
    """Нормализация записи кандидата для select_total_width."""
    v = _to_int(c.get("value"))
    if v is None or not (MIN_DIM_MM <= v <= MAX_DIM_MM):
        return None

    def f(key: str, default: float) -> float:
        val = _to_float(c.get(key))
        return default if val is None else val

    return {
        "value": v,
        "x": f("x", 0.5),
        "y": f("y", 0.66),
        "w": f("w", 0.0),
        "h": f("h", 0.0),
    }


def _norm_candidate(
    value: Any,
    x: Any,
    y: Any,
    w: Any,
    h: Any,
    img_w: int | None,
    img_h: int | None,
) -> dict | None:
    """Кандидат → нормализованный dict (0..1) с фильтром 200..8000."""
    v = _to_int(value)
    if v is None or not (MIN_DIM_MM <= v <= MAX_DIM_MM):
        return None

    def to01(val: Any, dim: int | None, default: float) -> float:
        f = _to_float(val)
        if f is None:
            return default
        if f > 1.0:
            if dim:
                f = f / dim
            elif f <= 100.0:
                f = f / 100.0  # проценты
        return max(0.0, min(1.0, f))

    return {
        "value": v,
        "x": to01(x, img_w, 0.5),
        "y": to01(y, img_h, 0.66),
        "w": to01(w, img_w, 0.08),
        "h": to01(h, img_h, 0.03),
    }


def _int_groups(text: str) -> list[int]:
    """Целые числа из текста: 3–5 цифр целиком или группы по 3–4 цифры."""
    if not text:
        return []
    clean = re.sub(r"\s+", "", text)
    if clean.isdigit() and 3 <= len(clean) <= 5:
        return [int(clean)]
    return [int(m.group()) for m in re.finditer(r"\d{3,4}", text)]


def _to_int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        s = re.sub(r"[^\d]", "", v)  # "1581 мм" / "1 581" → 1581
        if s:
            try:
                return int(s)
            except ValueError:
                return None
    return None


def _to_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:[.,]\d+)?", v)
        if m:
            try:
                return float(m.group().replace(",", "."))
            except ValueError:
                return None
    return None


def _first_key(d: dict, keys) -> Any | None:
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return None


def _warn_once(message: str) -> None:
    """WARNING один раз за процесс — конвейер работает как раньше."""
    global _warned
    if not _warned:
        _warned = True
        logger.warning(message)
