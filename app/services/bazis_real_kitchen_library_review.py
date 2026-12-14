"""Карточки приёмки и reviewed-манифест для библиотеки БАЗИС."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path

from app.services.bazis_real_kitchen_b import (
    confirmed_b_modules,
    load_library_bundle,
)

ROOT = Path(__file__).resolve().parents[2]
INDEX_PATH = ROOT / "docs" / "bazis" / "B3D_INDEX.csv"
LIBRARY_ROOT = Path(r"D:\BazisMebel")
MANIFEST_PATH = (
    ROOT / "docs" / "bazis" / "real_kitchen_02"
    / "reviewed_modules_pending_2026-12-15.json"
)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def acceptance_cards(bundle: dict | None = None) -> list[dict]:
    """Карточки пяти ранее испытанных конструкций (диагностический PASS)."""
    bundle = bundle if bundle is not None else load_library_bundle()
    cards = []
    for module in bundle.get("modules") or []:
        cards.append({
            "id": module.get("id"),
            "library_type": module.get("library_type"),
            "construction_id": module.get("construction_id"),
            "real_module_id": module.get("real_module_id"),
            "source_file": module.get("source_file"),
            "source_sha256": module.get("source_sha256"),
            "reload_job": module.get("reload_job"),
            "axis": module.get("axis"),
            "delta_mm": module.get("delta_mm"),
            "measured_mm": module.get("measured_mm"),
            "panel_count": len(module.get("panels") or []),
            "status": "diagnostic_pass_pending_technologist",
            "production_verified": False,
            "technologist_checks": [
                "соединения и стяжки после изменения размера",
                "сверловка и пазы под фурнитуру",
                "кромка: толщина, ширина, стороны",
                "текстура/направление рисунка",
                "зазоры дверей и ящиков",
                "готовые системы ящиков: подбор типоразмера, не растяжение",
                "количество и положение крепежа/петель",
            ],
            "decision": {
                "reviewed_by": None,
                "reviewed_at": None,
                "evidence": None,
                "approved": False,
            },
        })
    return cards


def _feature_match(name: str, module: dict) -> bool:
    low = name.casefold()
    doors = int(module.get("facades") or 0)
    drawers = int(module.get("drawers") or 0)
    if drawers:
        if "ящ" not in low:
            return False
        if "2ящ" not in low and "1ящ" not in low:
            return False
    elif "ящ" in low:
        return False
    if doors == 1:
        if "1д" not in low or "2д" in low or "1д+" in low:
            return False
    elif doors == 2:
        if "2д" not in low:
            return False
    elif doors == 0 and "д" in low and ("-2д" in low or "-1д" in low):
        # Для бездверной базы допускаем только кандидатов без дверей.
        return False
    return True


def library_candidates(
    modules: list[dict] | None = None,
    *,
    index: Path | None = None,
    library_root: Path | None = None,
    limit: int = 5,
) -> list[dict]:
    """Кандидаты библиотечных конструкций для подтверждённых модулей B."""
    from scripts.bazis_module_selector import discover

    targets = deepcopy(modules) if modules is not None else confirmed_b_modules()
    index = index or INDEX_PATH
    library_root = library_root or LIBRARY_ROOT
    result = []
    for module in targets:
        target = {
            "width": module["width_mm"],
            "height": module["height_mm"],
            "depth": module["depth_mm"],
        }
        found = discover(
            index, module["type"], target, limit=200
        )
        filtered = [
            row for row in found
            if _feature_match(str(row.get("name") or ""), module)
        ] or found
        candidates = []
        for row in filtered[:limit]:
            source = library_root / str(row["path"])
            sha = _sha(source) if source.is_file() else None
            candidates.append({
                "name": row["name"],
                "path": row["path"],
                "nominal_mm": row["nominal_mm"],
                "source_sha256": sha,
                "delta_mm": {
                    axis: round(
                        float(row["nominal_mm"].get(axis, 0))
                        - float(target[axis]), 2
                    )
                    for axis in ("width", "height", "depth")
                },
            })
        result.append({
            "module_id": module.get("id"),
            "type": module.get("type"),
            "target_mm": target,
            "features": {
                "facades": module.get("facades"),
                "drawers": module.get("drawers"),
            },
            "construction_id": None,
            "candidates": candidates,
            "exact_nominal_match": any(
                all(abs(float(c["nominal_mm"][axis]) - float(target[axis])) <= 1.0
                    for axis in ("width", "height", "depth"))
                for c in candidates
            ),
            "note": (
                "Точное совпадение по имени файла отсутствует; требуется "
                "измерение в БАЗИС и подтверждение конструкции технологом."
                if not any(
                    all(abs(float(c["nominal_mm"][axis]) - float(target[axis])) <= 1.0
                        for axis in ("width", "height", "depth"))
                    for c in candidates
                ) else ""
            ),
        })
    return result


def candidates_for_module(
    module: dict,
    *,
    index: Path | None = None,
    library_root: Path | None = None,
    limit: int = 3,
) -> dict:
    """Кандидаты библиотеки для одного распознанного/подтверждённого модуля."""
    from scripts.bazis_module_selector import discover

    index = index or INDEX_PATH
    library_root = library_root or LIBRARY_ROOT
    module_type = str(module.get("type") or "lower_base")
    feature_source = {
        "facades": module.get("facades") or 0,
        "drawers": module.get("drawers") or 0,
    }
    if isinstance(feature_source["facades"], dict):
        feature_source["facades"] = int(
            feature_source["facades"].get("count") or 0
        )
    if isinstance(feature_source["drawers"], dict):
        feature_source["drawers"] = int(
            feature_source["drawers"].get("count") or 0
        )
    if feature_source["drawers"]:
        selector_type = "drawer_base"
    elif module_type in {"penal", "tall", "tall_cabinet"}:
        selector_type = "tall"
    elif module_type == "corner":
        selector_type = "corner"
    elif module_type.startswith("upper"):
        selector_type = "upper_base"
    else:
        selector_type = "lower_base"
    target = {
        "width": float(module.get("width_mm") or module.get("width") or 0),
        "height": float(module.get("height_mm") or module.get("height") or 0),
        "depth": float(module.get("depth_mm") or module.get("depth") or 0),
    }
    found = discover(index, selector_type, target, limit=200)
    filtered = [
        row for row in found
        if _feature_match(
            str(row.get("name") or ""),
            {"facades": feature_source["facades"],
             "drawers": feature_source["drawers"]},
        )
    ] or found
    candidates = []
    for row in filtered[:limit]:
        source = library_root / str(row["path"])
        candidates.append({
            "name": row["name"],
            "path": row["path"],
            "nominal_mm": row["nominal_mm"],
            "source_sha256": _sha(source) if source.is_file() else None,
            "delta_mm": {
                axis: round(
                    float(row["nominal_mm"].get(axis, 0))
                    - float(target[axis]), 2
                )
                for axis in ("width", "height", "depth")
            },
        })
    return {
        "module_id": module.get("module_id") or module.get("id"),
        "recognized_type": module_type,
        "library_type": selector_type,
        "target_mm": target,
        "features": feature_source,
        "candidates": candidates,
        "status": "needs_technologist_confirmation",
        "reviewed_selection": None,
        "blocking_reasons": ["нет reviewed-манифеста для точного выбора"],
    }


def pending_manifest(candidates: list[dict]) -> dict:
    """Манифест-заготовка: статус pending_review, без фиктивного проверяющего."""
    rows = []
    for item in candidates:
        for candidate in item.get("candidates") or []:
            rows.append({
                "id": (
                    f"pending:REAL-KITCHEN-02:{item['module_id']}:"
                    f"{candidate['name']}"
                ),
                "type": item["type"],
                "construction_id": None,
                "features": item["features"],
                "root": "library",
                "path": candidate["path"],
                "nominal_mm": candidate["nominal_mm"],
                "target_mm": item["target_mm"],
                "measured_mm": None,
                "sha256": candidate.get("source_sha256"),
                "status": "pending_review",
                "reviewed_by": None,
                "reviewed_at": None,
                "evidence": None,
                "required_checks": [
                    "измерить фактический B3D в БАЗИС (measured_mm)",
                    "подтвердить construction_id и features",
                    "подтвердить/задать resize-план до target_mm",
                    "проверить sha256 и проставить reviewed_by",
                ],
            })
    return {
        "schema_version": 1,
        "project": "REAL-KITCHEN-02",
        "status": "pending_technologist_review",
        "note": (
            "Ни одна запись не имеет status=reviewed. selector вернёт "
            "no_exact_reviewed_module до фактического подтверждения технологом."
        ),
        "modules": rows,
    }


def promote_modules(
    manifest: dict, decisions: list[dict]
) -> dict:
    """Применить фактические подписи технолога к выбранным строкам."""
    result = deepcopy(manifest)
    for decision in decisions:
        reviewer = str(decision.get("reviewed_by") or "").strip()
        if not reviewer or reviewer.casefold() in {"технолог", "pending", "test"}:
            raise ValueError("reviewed_by должен содержать фактическое имя технолога")
        target_id = str(decision.get("id") or "")
        row = next(
            (item for item in result["modules"] if item["id"] == target_id),
            None,
        )
        if row is None:
            raise ValueError(f"строка манифеста не найдена: {target_id}")
        if not decision.get("evidence"):
            raise ValueError("evidence обязателен")
        if not decision.get("measured_mm"):
            raise ValueError("measured_mm обязателен")
        if not decision.get("construction_id"):
            raise ValueError("construction_id обязателен")
        row.update({
            "status": "reviewed",
            "reviewed_by": reviewer,
            "reviewed_at": decision.get("reviewed_at"),
            "evidence": decision.get("evidence"),
            "measured_mm": decision.get("measured_mm"),
            "construction_id": decision.get("construction_id"),
            "features": decision.get("features", row.get("features")),
            "sha256": decision.get("sha256", row.get("sha256")),
        })
    return result


__all__ = [
    "INDEX_PATH",
    "LIBRARY_ROOT",
    "MANIFEST_PATH",
    "acceptance_cards",
    "library_candidates",
    "pending_manifest",
    "promote_modules",
]
