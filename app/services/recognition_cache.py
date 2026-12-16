"""
Кэш признания vision-модели (протокол стабильности, часть 1 — «кэш признания»).

Ключ кэша — картинка + промпт:
    data/recognition_cache/{sha256(image)[:16]}_{sha256(prompt)[:8]}.json

Структура записи:
    {
        "image_key":      str,   # sha256 содержимого картинки, первые 16 hex
        "prompt_version": str,   # sha256 текста промпта, первые 8 hex
        "data":           {...}, # РЕЗУЛЬТАТ признания (не сырой ответ модели)
        "approved":       bool,  # подтверждён ли результат (scale_ok/consensus)
        "attempts":       int,   # число реальных vision-вызовов, потраченных на результат
        "saved_at":       str,   # ISO timestamp (UTC)
    }

data хранит результат признания:
    {"modules": [dict'ы RecognizedModule], "zone_type", "materials",
     "confidence", "total_width_mm", "scale_ok", "door_count", "notes"?}

Повреждённый JSON трактуется как промах (load → None) и перезаписывается
при следующем save(). Каталог data/recognition_cache/ уже внесён в .gitignore.
"""

import dataclasses
import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Каталог кэша: <repo>/data/recognition_cache/
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "recognition_cache"

CACHE_ALGORITHM_VERSION = "cache-v2"
OCR_VERSION = "tesseract-5.4"
RECONSTRUCTION_VERSION = "reconstruct-stage8-2026-12-17"
MODULE_LIBRARY_VERSION = "2026-12-13"
SCHEMA_VERSION = "1.0"

# Кэш реконструкции хранится отдельно от ответа модели: сырые наблюдения
# можно переиспользовать, даже когда алгоритм пересборки корпусов изменился.
RECONSTRUCTION_CACHE_DIR = (
    Path(__file__).resolve().parents[2] / "data" / "reconstruction_cache"
)


def cache_versions() -> dict[str, str]:
    """Версии, влияющие на распознавание и реконструкцию."""
    try:
        from app.config import settings

        vlm = (
            f"{getattr(settings, 'vision_provider', '')}|"
            f"{getattr(settings, 'vision_model', '')}|"
            f"{getattr(settings, 'local_vision_model', '')}|"
            f"{getattr(settings, 'deepseek_vision_model', '')}"
        )
    except Exception:  # noqa: BLE001 — кэш не должен падать без конфигурации
        vlm = "unknown"
    return {
        "cache": CACHE_ALGORITHM_VERSION,
        "ocr": OCR_VERSION,
        "reconstruction": RECONSTRUCTION_VERSION,
        "library": MODULE_LIBRARY_VERSION,
        "schema": SCHEMA_VERSION,
        "vlm": vlm,
    }


def versions_hash() -> str:
    payload = json.dumps(cache_versions(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def reconstruction_key(
    raw_observation: dict[str, Any],
    params: dict[str, Any] | None = None,
    *,
    version: str | None = None,
) -> str:
    """Ключ кэша реконструкции: сырые наблюдения + параметры + версия."""
    payload = {
        "raw": raw_observation,
        "params": params or {},
        "version": version or RECONSTRUCTION_VERSION,
    }
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, default=str
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


def reconstruction_cache_path(
    raw_observation: dict[str, Any],
    params: dict[str, Any] | None = None,
    *,
    version: str | None = None,
) -> Path:
    return RECONSTRUCTION_CACHE_DIR / (
        f"{reconstruction_key(raw_observation, params, version=version)}_"
        f"{(version or RECONSTRUCTION_VERSION)[:12]}.json"
    )


def load_reconstruction(
    raw_observation: dict[str, Any],
    params: dict[str, Any] | None = None,
    *,
    version: str | None = None,
) -> dict[str, Any] | None:
    """Прочитать результат пересборки, только если совпала версия."""
    path = reconstruction_cache_path(raw_observation, params, version=version)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, ValueError, OSError):
        return None
    if not isinstance(record, dict):
        return None
    expected = version or RECONSTRUCTION_VERSION
    if record.get("reconstruction_version") != expected:
        return None
    result = record.get("result")
    return result if isinstance(result, dict) else None


def save_reconstruction(
    raw_observation: dict[str, Any],
    result: dict[str, Any],
    params: dict[str, Any] | None = None,
    *,
    version: str | None = None,
) -> Path:
    RECONSTRUCTION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = reconstruction_cache_path(raw_observation, params, version=version)
    record = {
        "reconstruction_version": version or RECONSTRUCTION_VERSION,
        "params": params or {},
        "raw_sha256": hashlib.sha256(
            json.dumps(
                raw_observation, sort_keys=True, ensure_ascii=False, default=str
            ).encode("utf-8")
        ).hexdigest(),
        "result": result,
        "saved_at": datetime.now(UTC).isoformat(),
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    tmp.replace(path)
    return path


def image_key(image_path) -> str:
    """Первые 16 hex-цифр sha256 СОДЕРЖИМОГО файла картинки."""
    h = hashlib.sha256()
    with open(image_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def prompt_version(prompt_text: str) -> str:
    """Первые 8 hex-цифр sha256 текста промпта.

    Переводы строк нормализуются: файл в git хранится с LF, а на Windows
    читается с CRLF — без нормализации один и тот же промпт даёт разные ключи
    и кэш «не находит» свои же записи.
    """
    normalized = prompt_text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]


def cache_path(image_path, prompt_text) -> Path:
    """Полный ключ: документ + промпт + версии VLM/OCR/схемы/библиотеки."""
    return CACHE_DIR / (
        f"{image_key(image_path)}_{prompt_version(prompt_text)}_"
        f"{versions_hash()}.json"
    )


def _cache_path(image_path, prompt_text) -> Path:
    return cache_path(image_path, prompt_text)


def load(image_path, prompt_text) -> dict | None:
    """Прочитать запись кэша.

    Промах (файла нет) или повреждённый JSON → None: трактуем как промах,
    следующая запись save() перезапишет файл.
    """
    path = _cache_path(image_path, prompt_text)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("корень кэша — не объект")
        versions = data.get("versions")
        if isinstance(versions, dict):
            recorded = versions.get("reconstruction")
            if recorded and recorded != RECONSTRUCTION_VERSION:
                logger.info(
                    "Кэш %s собран другой версией реконструкции (%s != %s) — "
                    "считаем промахом",
                    path.name, recorded, RECONSTRUCTION_VERSION,
                )
                return None
        return data
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, ValueError, TypeError, OSError) as exc:
        logger.warning("Повреждённый кэш %s (%s) — трактуем как промах", path.name, exc)
        return None


def load_previous_nonempty(
    image_path, prompt_text
) -> tuple[dict, str] | None:
    """Найти предыдущий непустой кэш листа, если текущий ответ пуст.

    Возвращает (payload, имя файла). Используется только как явный
    fallback с пометкой ``from_cache_previous_prompt``: менеджер должен
    подтвердить такой черновик.
    """
    try:
        current = cache_path(image_path, prompt_text).name
        prefix = f"{image_key(image_path)}_"
        candidates = sorted(
            CACHE_DIR.glob(f"{prefix}*.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for path in candidates:
            if path.name == current:
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (payload.get("data") or {}).get("modules"):
                return payload, path.name
    except Exception as exc:  # noqa: BLE001
        logger.warning("Fallback кэша распознавания не удался: %s", exc)
    return None


def save(
    image_path,
    prompt_text,
    data: dict,
    approved: bool,
    attempts: int,
    raw: dict | None = None,
) -> Path:
    """Записать результат признания (атомарно: .tmp → replace).

    `raw` — сырые наблюдения VLM; `data` — реконструированные модули.
    Это разные стадии, их нельзя смешивать.
    """
    ik = image_key(image_path)
    pv = prompt_version(prompt_text)
    payload = {
        "image_key": ik,
        "prompt_version": pv,
        "versions": cache_versions(),
        "raw_observation": raw or {},
        "reconstruction": data,
        "reconstruction_version": RECONSTRUCTION_VERSION,
        "stage": "manager_confirmed" if approved else "reconstructed",
        "data": data,
        "approved": bool(approved),
        "attempts": int(attempts),
        "saved_at": datetime.now(UTC).isoformat(),
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = cache_path(image_path, prompt_text)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(path)
    return path


def approve(image_path, prompt_text) -> dict | None:
    """Пометить существующую запись кэша approved=True."""
    path = _cache_path(image_path, prompt_text)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("корень кэша — не объект")
        data["approved"] = True
        data["stage"] = "manager_confirmed"
        data["confirmed_by_manager"] = True
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return data
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, ValueError, TypeError, OSError) as exc:
        logger.warning("Не удалось подтвердить кэш %s: %s", path.name, exc)
        return None


# ════════════════════════════════════════════════════════════════
# СЕРИАЛИЗАЦИЯ RecognizedModule ↔ dict
# ════════════════════════════════════════════════════════════════

def module_to_dict(module) -> dict:
    """RecognizedModule (или уже dict) → сериализуемый dict.

    dataclasses.asdict: facades/drawers — обычные dict'ы, bbox — обычный dict.
    """
    if isinstance(module, dict):
        return dict(module)
    return dataclasses.asdict(module)


def dict_to_module(data: dict):
    """dict → RecognizedModule (лишние ключи отбрасываются).

    Импорт image_analyzer ленивый: модуль тяжёлый (httpx/PIL),
    а кэш должен оставаться лёгким для тестов без сети.
    """
    from app.services.image_analyzer import RecognizedModule

    if not isinstance(data, dict):
        raise TypeError(f"Данные модуля — не объект: {type(data).__name__}")
    fields = {f.name for f in dataclasses.fields(RecognizedModule)}
    payload = {k: v for k, v in data.items() if k in fields}
    required = {"type", "width", "depth", "height"}
    if not required <= set(payload):
        raise ValueError(
            f"В данных модуля нет обязательных полей: {sorted(required - set(payload))}"
        )
    return RecognizedModule(**payload)


def modules_to_dicts(modules: list[Any]) -> list[dict]:
    """Список RecognizedModule → список dict'ов для data кэша."""
    return [module_to_dict(m) for m in modules]


def dicts_to_modules(items: list[dict]) -> list[Any]:
    """Список dict'ов из кэша → список RecognizedModule.

    Битые элементы пропускаются с предупреждением (кэш не должен ронять конвейер).
    """
    result = []
    for it in items or []:
        try:
            result.append(dict_to_module(it))
        except (ValueError, TypeError) as exc:
            logger.warning("Пропущен модуль из кэша: %s", exc)
    return result


def clear(image_path: str | Path | None = None, prompt_text: str | None = None) -> int:
    """Удалить кэш: для одного листа (image_path) или весь. Возвращает число файлов.

    Нужно, когда правила поменялись, а текст промпта — нет: иначе вернётся
    старое распознавание.
    """
    if image_path is not None:
        key = image_key(image_path)
        if prompt_text is not None:
            targets = [_cache_path(image_path, prompt_text)]
        else:
            targets = list(CACHE_DIR.glob(f"{key}_*.json"))
    else:
        targets = list(CACHE_DIR.glob("*.json"))

    removed = 0
    for path in targets:
        if path.exists():
            path.unlink()
            removed += 1
    return removed
