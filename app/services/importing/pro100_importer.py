"""Импорт выгрузки ПРО100.

Поддержаны два реально проверенных источника:

* каталог экспорта со `details.txt` (скрипты `scripts/pro100_export.py` /
  `scripts/pro100_batch.py`): разбираем строки деталировки;
* файл проекта `.sto`: сохраняем как исходник и автоматически запускаем
  установленный ПРО100, чтобы выгрузить и разобрать «Список деталей».
  Если программа недоступна или выгрузка не удалась, файл сохраняется,
  а в метаданных явно остаётся `parsed=false`.

Сам бинарный формат `.sto` не документирован; деталировку получаем штатными
отчётами ПРО100, а не разбором закрытых байтов.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from app.services.importing.base import (
    BaseProjectImporter,
    ImportedProject,
    ImportValidationError,
    utc_now,
)

logger = logging.getLogger(__name__)

MAX_PRO100_FILE_BYTES = 200 * 1024 * 1024
EXPORT_TEXT_FILES = ("details.txt", "elements.txt", "estimate.txt", "materials.txt")
STO_MAGIC = b"*D?\x03\xbb\x91\\\x1c"


def _max_pro100_file_bytes() -> int:
    """Текущий лимит из настроек (по умолчанию 200 МБ, не 20 МБ)."""
    try:
        from app.config import settings

        return max(1, int(settings.import_max_pro100_mb)) * 1024 * 1024
    except Exception:
        return MAX_PRO100_FILE_BYTES


def _optional_number(text: str) -> float | None:
    """Число из колонки; пустая/нечисловая/NaN/Infinity ячейка — None."""
    cleaned = (text or "").strip().replace(",", ".")
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    # NaN/Infinity нельзя пускать в площадь и количество: они отравляют
    # суммы и делают «бесконечную» деталь.
    if not math.isfinite(value):
        return None
    return value


def parse_details_line(line: str) -> dict[str, Any] | None:
    """Разобрать строку «Списка деталей» ПРО100 по фиксированным TAB-колонкам.

    Реальный экспорт — ровно 8 колонок:

        [название] W [разделитель] H [разделитель] толщина количество материал

    Материал — **строка**, а не число: в выгрузках встречаются числовые коды
    `00` и `217`. Раньше парсер отбрасывал пустые ячейки, код материала
    попадал в числовой ряд и сдвигал окно: строка с кодом `217` давала
    количество 217 деталей, код `00` — количество 0 с принудительной заменой
    на 1. Теперь колонки читаются по позициям, а количество не подменяется.

    Для совместимости поддержаны старые 7- и 6-колоночные строки (с глубиной
    и без), но числовой код материала в них не допускается: последняя колонка
    обязана быть непустой строкой материала.
    """
    raw = (line or "").lstrip("\ufeff")
    if not raw.strip():
        return None
    parts = raw.split("\t")

    if len(parts) == 8:
        # 8 колонок: имя, W, sep, H, sep, толщина, количество, материал.
        name = parts[0].strip()
        width = _optional_number(parts[1])
        height = _optional_number(parts[3])
        thickness = _optional_number(parts[5])
        quantity = _optional_number(parts[6])
        material = parts[7].strip()
        depth = None
        layout = "pro100_8"
    elif len(parts) == 7:
        # Старый формат: имя, W, H, глубина, толщина, количество, материал.
        name = parts[0].strip()
        width = _optional_number(parts[1])
        height = _optional_number(parts[2])
        depth = _optional_number(parts[3])
        thickness = _optional_number(parts[4])
        quantity = _optional_number(parts[5])
        material = parts[6].strip()
        layout = "legacy_7"
    elif len(parts) == 6:
        # Старый формат без глубины: имя, W, H, толщина, количество, материал.
        name = parts[0].strip()
        width = _optional_number(parts[1])
        height = _optional_number(parts[2])
        depth = None
        thickness = _optional_number(parts[3])
        quantity = _optional_number(parts[4])
        material = parts[5].strip()
        layout = "legacy_6"
    else:
        return None

    if width is None or height is None or thickness is None:
        return None

    # Количество не подменяем единицей: 0/пусто — это отсутствие детали,
    # а не одна деталь. Дробное количество для штучной детали недопустимо:
    # не округляем его молча, а помечаем строку невалидной.
    quantity_fractional = (
        quantity is not None
        and math.isfinite(quantity)
        and not float(quantity).is_integer()
    )
    quantity_valid = (
        quantity is not None and quantity >= 0 and not quantity_fractional
    )
    quantity_int = round(quantity) if quantity_valid else 0

    is_panel = (
        quantity_valid
        and quantity_int > 0
        and 2 <= thickness <= 60
        and 0 < width <= 3200
        and 0 < height <= 3200
        and not material.startswith("Покрытия")
    )
    return {
        "name": name,
        "width_mm": _number(width),
        "height_mm": _number(height),
        "depth_mm": _number(depth) if depth is not None else None,
        "thickness_mm": _number(thickness),
        "quantity": quantity_int,
        "quantity_valid": quantity_valid,
        "quantity_raw": quantity,
        "quantity_fractional": quantity_fractional,
        "material": material,
        "is_panel": is_panel,
        "layout": layout,
    }



def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 2)


def _looks_like_pro100_sto(payload: bytes) -> bool:
    """Отличить настоящий проект ПРО100 от произвольного файла с расширением .sto."""
    return payload.startswith(STO_MAGIC)


def _export_sto_to_details(sto: Path, out_dir: Path) -> dict[str, Any]:
    """Автоматически выгрузить отчёты ПРО100 через установленную программу."""
    if os.name != "nt":
        return {"status": "windows_only"}
    try:
        from scripts.pro100_export import EXE, export
    except Exception as exc:  # noqa: BLE001 — нет Windows-зависимостей
        return {"status": "unavailable", "error": str(exc)}
    if not Path(EXE).is_file():
        return {"status": "pro100_not_found", "exe": str(EXE)}
    try:
        return export(sto, out_dir)
    except Exception as exc:
        logger.exception("Не удалось автоматически выгрузить ПРО100 из %s", sto)
        return {"status": "error", "error": str(exc)}


class Pro100Importer(BaseProjectImporter):
    """Импорт выгрузки ПРО100 (details.txt / каталог экспорта / .sto)."""

    source_type = "pro100"

    def can_import(self, source: Path) -> bool:
        if source.is_dir():
            return _find_details(source) is not None
        if not source.is_file():
            return False
        if source.suffix.lower() == ".sto":
            return True
        return source.name.lower() == "details.txt"

    async def _payload(self, source: Path) -> bytes:
        if source.is_dir():
            chunks = []
            for path in _export_files(source):
                try:
                    chunks.append(path.read_bytes())
                except OSError as exc:
                    raise ImportValidationError(
                        f"Не удалось прочитать «{path.name}»: {exc}"
                    ) from exc
            if not chunks:
                raise ImportValidationError("В каталоге экспорта нет файлов")
            return b"\n".join(chunks)
        size = source.stat().st_size
        if size <= 0:
            raise ImportValidationError(f"Файл ПРО100 пустой: {source.name}")
        max_bytes = _max_pro100_file_bytes()
        if size > max_bytes:
            raise ImportValidationError(
                f"Файл ПРО100 больше {max_bytes // (1024 * 1024)} МБ"
            )
        return source.read_bytes()

    async def _do_import(
        self,
        source: Path,
        project_id: str,
        payload: bytes,
    ) -> ImportedProject:
        warnings: list[str] = []
        source_files: list[str] = []

        if source.is_file() and source.suffix.lower() == ".sto":
            saved = self.store.save_source(project_id, source, data=payload)
            if _looks_like_pro100_sto(payload):
                exported = await self._export_sto(source, project_id, saved)
                if exported is not None:
                    return exported
            warnings.append(
                "Файл .sto сохранён, но его формат не разобран. Для расчёта "
                "выгрузите «Список деталей» (details.txt) средствами ПРО100."
            )
            return ImportedProject(
                project_id=project_id,
                source_type=self.source_type,
                original_filename=source.name,
                source_files=[str(saved)],
                pages=[],
                extracted_images=[],
                metadata={
                    "format": "pro100_sto",
                    "parsed": False,
                    "file_size": len(payload),
                },
                created_at=utc_now(),
                warnings=warnings,
            )

        if source.is_dir():
            original_filename = source.name
            details_path = _find_details(source)
            files = _export_files(source)
        else:
            original_filename = source.parent.name or source.name
            details_path = source
            files = [source]

        if details_path is None:
            raise ImportValidationError(
                "В каталоге ПРО100 нет details.txt — выгрузите «Список деталей»"
            )

        details_data = payload if source.is_file() else details_path.read_bytes()
        for path in files:
            try:
                data = details_data if path == details_path else path.read_bytes()
                saved = self.store.save_source(
                    project_id, path, data=data, filename=path.name
                )
            except OSError as exc:
                warnings.append(f"Файл «{path.name}» не сохранён: {exc}")
                continue
            source_files.append(str(saved))

        rows = _parse_details(details_data.decode("utf-8", errors="replace"))
        panels = [row for row in rows if row["is_panel"]]
        if not rows:
            warnings.append(
                "В details.txt не найдено ни одной строки детали — проверьте выгрузку"
            )
        details_file = self.store.save_json(project_id, "details.json", rows)
        screenshot = next(
            (
                str(saved)
                for saved in source_files
                if Path(saved).name.lower() in {"screenshot.png", "screenshot.jpg"}
            ),
            None,
        )
        metadata = {
            "format": "pro100_export",
            "parsed": True,
            "details_count": len(rows),
            "panels_count": len(panels),
            "details_path": str(details_file),
            "screenshot": screenshot,
            "source_filename": details_path.name,
        }
        return ImportedProject(
            project_id=project_id,
            source_type=self.source_type,
            original_filename=original_filename,
            source_files=source_files,
            pages=[],
            extracted_images=[],
            metadata=metadata,
            created_at=utc_now(),
            warnings=warnings,
        )

    async def _export_sto(
        self,
        source: Path,
        project_id: str,
        saved_sto: Path,
    ) -> ImportedProject | None:
        """Выгрузить деталировку из .sto установленным ПРО100 и разобрать её."""
        export_dir = Path(tempfile.mkdtemp(prefix="pro100-export-"))
        try:
            result = await asyncio.to_thread(
                _export_sto_to_details, source, export_dir
            )
            details_path = export_dir / "details.txt"
            if result.get("status") != "ok" or not details_path.is_file():
                logger.info(
                    "Автовыгрузка ПРО100 из %s не удалась: %s",
                    source.name, result.get("status"),
                )
                return None

            source_files = [str(saved_sto)]
            for path in sorted(export_dir.iterdir(), key=lambda p: p.name.lower()):
                if not path.is_file():
                    continue
                saved_path = self.store.save_source(project_id, path)
                source_files.append(str(saved_path))

            rows = _parse_details(
                details_path.read_text(encoding="utf-8", errors="replace")
            )
            panels = [row for row in rows if row["is_panel"]]
            warnings: list[str] = []
            if not rows:
                warnings.append(
                    "В автоматической выгрузке ПРО100 не найдено ни одной строки "
                    "детали — проверьте проект"
                )
            details_file = self.store.save_json(project_id, "details.json", rows)
            screenshot = next(
                (
                    saved
                    for saved in source_files
                    if Path(saved).name.lower() in {"screenshot.png", "screenshot.jpg"}
                ),
                None,
            )
            metadata = {
                "format": "pro100_export",
                "source_format": "pro100_sto",
                "parsed": True,
                "details_count": len(rows),
                "panels_count": len(panels),
                "details_path": str(details_file),
                "screenshot": screenshot,
                "source_filename": "details.txt",
                "sto_export_status": "ok",
            }
            return ImportedProject(
                project_id=project_id,
                source_type=self.source_type,
                original_filename=source.name,
                source_files=source_files,
                pages=[],
                extracted_images=[],
                metadata=metadata,
                created_at=utc_now(),
                warnings=warnings,
            )
        except Exception:
            logger.exception(
                "Ошибка автоматической выгрузки ПРО100 из %s", source.name
            )
            return None
        finally:
            shutil.rmtree(export_dir, ignore_errors=True)


def _find_details(directory: Path) -> Path | None:
    for path in directory.iterdir():
        if path.is_file() and path.name.lower() == "details.txt":
            return path
    return None


def _export_files(directory: Path) -> list[Path]:
    """Файлы экспорта ПРО100: известные текстовые отчёты и проект .sto."""
    files: list[Path] = []
    for path in sorted(directory.iterdir(), key=lambda item: item.name.lower()):
        if not path.is_file():
            continue
        if (
            path.name.lower() in EXPORT_TEXT_FILES
            or path.suffix.lower() == ".sto"
            or path.name.lower() in {"screenshot.png", "screenshot.jpg"}
        ) and path.stat().st_size <= _max_pro100_file_bytes():
            files.append(path)
    return files


def _parse_details(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines():
        parsed = parse_details_line(line.lstrip("\ufeff"))
        if parsed is not None:
            rows.append(parsed)
    return rows
