"""Режимы распознавания и единая структура мебельного проекта.

Разделяет подтверждённые параметры и предположения. Фото/рендер обрабатываются
без обязательной размерной цепочки; чертёж — существующим bbox/scale-путём.
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter

from app.services.image_analyzer import GeminiImageAnalyzer, RecognizedModule
from app.services.input_detection import Detection, detect_input

PHOTO_PROMPT = """Ты — конструктор корпусной мебели. Перед тобой фотография или
фотореалистичный рендер кухни. Не требуй размерных линий. Верни ТОЛЬКО JSON:

{
  "input_kind": "photo|render",
  "configuration": {"value": "linear|L|U|island|other", "confidence": 0..1},
  "zones": [{"name": "...", "confidence": 0..1}],
  "modules": [{
    "type": "lower_base|upper_base|penal|column|corner|tall|appliance|sink|hob|hood",
    "width_mm": 0, "height_mm": 0, "depth_mm": 0,
    "quantity": 1, "facades": 0, "drawers": 0, "glass": false,
    "materials": [], "position": "...",
    "confidence": 0..1,
    "confirmed": ["видимые признаки"],
    "assumptions": ["что не видно"]
  }],
  "materials": [],
  "assumptions": [],
  "overall_confidence": 0..1
}

Правила: невидимое внутреннее наполнение — только как assumption; не выдумывай
модули, которых не видно; не подгоняй количество под деталировку.
"""


@dataclass
class ProjectModule:
    id: str
    type: str
    width_mm: int
    height_mm: int
    depth_mm: int
    quantity: int = 1
    facades: int = 0
    drawers: int = 0
    glass: bool = False
    materials: list[str] = field(default_factory=list)
    position: str = ""
    confidence: float = 0.0
    confirmed: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    source: str = "vlm_photo"


@dataclass
class ProjectRecognition:
    input_type: str
    configuration: str
    modules: list[ProjectModule]
    materials: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    overall_confidence: float = 0.0
    source: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def from_recognized(modules: list[RecognizedModule], *, source: str = "vlm") -> list[ProjectModule]:
    result = []
    for index, module in enumerate(modules, start=1):
        facades = module.facades or {}
        drawers = module.drawers or {}
        result.append(ProjectModule(
            id=f"M{index:02d}", type=module.type,
            width_mm=int(module.width), height_mm=int(module.height), depth_mm=int(module.depth),
            quantity=int(module.quantity or 1), facades=int(facades.get("count") or 0),
            drawers=int(drawers.get("count") or 0), glass=bool(module.has_glass),
            confidence=float(getattr(module, "confidence", 0) or 0),
            assumptions=list(getattr(module, "assumptions", []) or []),
            source=source,
        ))
    return result


class PhotoRecognizer:
    """Один VLM-вызов в режиме фотографии; без drawing-фильтров."""

    def __init__(self, analyzer: GeminiImageAnalyzer | None = None):
        self.analyzer = analyzer or GeminiImageAnalyzer()

    async def raw_response(self, image_path: str | Path) -> str:
        """Сырой текст VLM до парсинга/фильтров."""
        image = Image.open(image_path).convert("RGB")
        image = ImageEnhance.Contrast(image).enhance(1.15).filter(ImageFilter.SHARPEN)
        image.thumbnail((1536, 1536))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=90)
        payload = base64.b64encode(buffer.getvalue()).decode("ascii")
        analyzer = self.analyzer
        client = await analyzer._get_client()
        messages = [{"role": "user", "content": [
            {"type": "text", "text": PHOTO_PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{payload}"}},
        ]}]
        return await analyzer._unified_request(
            client, analyzer._unified_targets(), messages
        )

    async def recognize(self, image_path: str | Path) -> ProjectRecognition:
        text = await self.raw_response(image_path)
        data = json.loads(self.analyzer._extract_json(text))
        modules = []
        for index, raw in enumerate(data.get("modules") or [], start=1):
            modules.append(ProjectModule(
                id=f"M{index:02d}", type=str(raw.get("type") or "unknown"),
                width_mm=int(raw.get("width_mm") or 0), height_mm=int(raw.get("height_mm") or 0),
                depth_mm=int(raw.get("depth_mm") or 0), quantity=max(1, int(raw.get("quantity") or 1)),
                facades=int(raw.get("facades") or 0), drawers=int(raw.get("drawers") or 0),
                glass=bool(raw.get("glass")), materials=list(raw.get("materials") or []),
                position=str(raw.get("position") or ""),
                confidence=float(raw.get("confidence") or 0),
                confirmed=list(raw.get("confirmed") or []), assumptions=list(raw.get("assumptions") or []),
            ))
        return ProjectRecognition(
            input_type="photo_render", configuration=str((data.get("configuration") or {}).get("value") or ""),
            modules=modules, materials=list(data.get("materials") or []),
            assumptions=list(data.get("assumptions") or []),
            overall_confidence=float(data.get("overall_confidence") or 0), source=str(image_path),
            meta={"raw": text},
        )

    async def recognize_staged(self, image_path: str | Path) -> ProjectRecognition:
        """Экспериментальный последовательный режим: целое -> зоны -> модули.

        Стадии не заменяют результат молча: каждый этап сохраняется в meta.
        """
        import tempfile

        whole = await self.recognize(image_path)
        modules = list(whole.modules)
        stage_log = [{"stage": "whole", "modules": len(modules)}]
        with Image.open(image_path) as source:
            width, height = source.size
            for name, box in (
                ("left", (0, 0, width // 2, height)),
                ("right", (width // 2, 0, width, height)),
                ("lower", (0, height // 2, width, height)),
            ):
                crop = source.convert("RGB").crop(box)
                crop.thumbnail((1536, 1536))
                with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as handle:
                    path = Path(handle.name)
                    crop.save(path, format="JPEG", quality=90)
                try:
                    part = await self.recognize(path)
                finally:
                    path.unlink(missing_ok=True)
                modules.extend(part.modules)
                stage_log.append({"stage": name, "modules": len(part.modules)})
        # Дедупликация только по типу/ширине/высоте: не выдаём совпадение за факт.
        merged = []
        seen = set()
        for module in modules:
            key = (module.type, round(module.width_mm, -1), round(module.height_mm, -1))
            if key in seen:
                continue
            seen.add(key)
            module.assumptions.append("стадия: целое/зоны; дубликаты удалены эвристически")
            merged.append(module)
        return ProjectRecognition(
            input_type="photo_render_staged", configuration=whole.configuration,
            modules=merged, materials=whole.materials,
            assumptions=whole.assumptions + ["последовательный режим: whole -> left/right/lower"],
            overall_confidence=whole.overall_confidence,
            source=str(image_path), meta={"stages": stage_log, "whole_raw": whole.meta.get("raw", "")},
        )


def apply_corrections(project: ProjectRecognition, corrections: list[dict]) -> ProjectRecognition:
    """Правки менеджера до подбора/построения модели."""
    by_id = {module.id: module for module in project.modules}
    for fix in corrections:
        module = by_id.get(str(fix.get("id")))
        if module is None:
            continue
        for key in ("width_mm", "height_mm", "depth_mm", "quantity", "facades", "drawers"):
            if key in fix:
                setattr(module, key, int(fix[key]))
        if "type" in fix:
            module.type = str(fix["type"])
        module.source = "manager_correction"
    return project


def route(source: str | Path, analyzer: GeminiImageAnalyzer | None = None) -> Detection:
    """Выбрать режим; PDF/чертёж обрабатываются вызывающим слоем."""
    return detect_input(source)
