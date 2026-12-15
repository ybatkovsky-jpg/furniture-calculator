"""Структурированное распознавание через RouterAI.

Основной механизм выбирается по результатам сравнительных испытаний;
рабочая модель проекта не меняется без отдельного решения. Резервная
модель используется для проверки спорных листов/элементов.
"""

from __future__ import annotations

import base64
import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from app.config import settings
from app.services.recognition_cache import prompt_version

PRIMARY_MODEL = "openai/gpt-6-luna"
RESERVE_MODEL = "qwen/qwen3-vl-235b-a22b-instruct"
PROMPT_FILES = {
    "photo": "prompts/recognition_photo.txt",
    "render": "prompts/recognition_render.txt",
    "drawing": "prompts/recognition_drawing.txt",
    "album": "prompts/recognition_album.txt",
}


def build_prompt(domain: str) -> str:
    schema = Path("prompts/recognition_schema.txt").read_text(
        encoding="utf-8"
    )
    specific = Path(
        PROMPT_FILES.get(domain, PROMPT_FILES["drawing"])
    ).read_text(encoding="utf-8")
    return schema.strip() + "\n\n" + specific.strip()


def _extract_json(text: str) -> dict | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?", "", text, flags=re.IGNORECASE
        ).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start:end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _data_uri(path: Path) -> str:
    image = Image.open(path).convert("RGB")
    if max(image.size) > 1536:
        ratio = 1536 / max(image.size)
        image = image.resize(
            (round(image.width * ratio), round(image.height * ratio)),
            Image.Resampling.LANCZOS,
        )
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return (
        "data:image/jpeg;base64,"
        + base64.b64encode(buffer.getvalue()).decode("ascii")
    )


def analyze_structured(
    image_path: str | Path,
    *,
    domain: str = "drawing",
    model: str | None = None,
    timeout: float = 240.0,
    max_tokens: int = 12000,
) -> dict[str, Any]:
    prompt = build_prompt(domain)
    model_id = model or PRIMARY_MODEL
    response = analyze_prompt(
        image_path,
        prompt,
        model=model_id,
        timeout=timeout,
        max_tokens=max_tokens,
    )
    parsed = response.pop("parsed")
    return {
        "model": model_id,
        "domain": domain,
        "prompt_version": prompt_version(prompt),
        "result": parsed,
        **response,
    }


def analyze_prompt(
    image_path: str | Path,
    prompt: str,
    *,
    model: str | None = None,
    timeout: float = 240.0,
    max_tokens: int = 12000,
) -> dict[str, Any]:
    """Вызвать модель с произвольным промптом и разобрать JSON."""
    path = Path(image_path)
    model_id = model or PRIMARY_MODEL
    payload = {
        "model": model_id,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": _data_uri(path)},
                },
            ],
        }],
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    response = requests.post(
        "https://routerai.ru/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.routerai_api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"RouterAI {response.status_code}: {response.text[:500]}"
        )
    body = response.json()
    choice = (body.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content") or ""
    parsed = _extract_json(content)
    if parsed is None:
        raise ValueError(
            f"Модель {model_id} вернула не-JSON или пустой ответ "
            f"(finish={choice.get('finish_reason')})"
        )
    return {
        "parsed": parsed,
        "usage": body.get("usage") or {},
        "finish_reason": choice.get("finish_reason"),
        "raw_text": content,
    }


def _uncertain_fields(module: dict[str, Any]) -> list[str]:
    fields = set(module.get("unconfirmed") or [])
    if not module.get("width_mm"):
        fields.add("width")
    if not module.get("height_mm"):
        fields.add("height")
    if not module.get("depth_mm"):
        fields.add("depth")
    if not module.get("shelves"):
        fields.add("shelves")
    if not module.get("niches"):
        fields.add("niches")
    if not module.get("materials"):
        fields.add("materials")
    return sorted(str(field) for field in fields)


def needs_verification(result: dict[str, Any]) -> dict[str, Any]:
    modules = result.get("modules") or []
    reasons = []
    if not modules:
        reasons.append("модули не обнаружены")
    if result.get("total_width_mm") is None:
        reasons.append("ширина не прочитана")
    if str(result.get("confidence") or "").lower() == "low":
        reasons.append("низкая уверенность ответа")
    for module in modules:
        try:
            confidence = float(module.get("confidence") or 1)
        except (TypeError, ValueError):
            confidence = 1.0
        if confidence < 0.65:
            reasons.append(
                f"низкая уверенность модуля {module.get('id')}"
            )
        if _uncertain_fields(module):
            reasons.append(
                f"модуль {module.get('id')}: "
                + ", ".join(_uncertain_fields(module))
            )
    return {
        "needed": bool(reasons),
        "reasons": reasons[:30],
    }


def _type_to_legacy(value: str | None) -> str:
    mapping = {
        "base_cabinet": "lower_base",
        "cabinet_body": "lower_base",
        "wall_cabinet": "upper_base",
        "tall_cabinet": "penal",
        "corner_cabinet": "corner",
        "wardrobe": "wardrobe",
        "sliding_wardrobe": "wardrobe",
        "dresser": "tumbler",
        "nightstand": "tumbler",
        "shelf_unit": "shelf_unit",
        "kitchen_island": "lower_base",
        "appliance_housing": "penal",
    }
    return mapping.get(str(value or ""), str(value or "lower_base"))


def to_legacy_modules(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Преобразовать структурированный ответ в модули Web-контура."""
    modules = []
    for index, module in enumerate(result.get("modules") or [], start=1):
        doors = module.get("doors") or []
        drawers = module.get("drawers") or []
        facades = {
            "count": len(doors),
            "type": (
                "glass"
                if doors and all(d.get("glass") for d in doors)
                else "doors"
            ),
        }
        width = module.get("width_mm") or 0
        height = module.get("height_mm") or 0
        depth = module.get("depth_mm") or 0
        modules.append({
            "type": _type_to_legacy(module.get("class")),
            "width": int(width or 0),
            "height": int(height or 0),
            "depth": int(depth or 0),
            "quantity": 1,
            "facades": facades,
            "drawers": {
                "count": len(drawers),
            } if drawers else None,
            "shelves": len(module.get("shelves") or []),
            "niches": len(module.get("niches") or []),
            "partitions": len(module.get("partitions") or []),
            "has_glass": bool(
                module.get("class") in {"upper_glass"}
                or (doors and all(d.get("glass") for d in doors))
            ),
            "needs_confirmation": True,
            "uncertain_fields": _uncertain_fields(module),
            "confidence": module.get("confidence"),
            "source": "structured_vlm",
            "notes": module.get("purpose"),
        })
    return modules


__all__ = [
    "PRIMARY_MODEL",
    "RESERVE_MODEL",
    "analyze_structured",
    "build_prompt",
    "needs_verification",
    "to_legacy_modules",
]
