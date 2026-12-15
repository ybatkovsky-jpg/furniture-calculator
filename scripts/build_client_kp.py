"""Три редактируемых комплектации одного заказа, Blender и клиентское КП."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import UTC, datetime, date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings
from app.services.bazis_auto_pipeline import detailing_from_b3d_trees
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    library_price_matches,
)
from app.services.commercial_terms import conditions as commercial_conditions
from app.services.kp_docx import build_kp_docx
from app.services.kp_pdf import build_kp_pdf
from app.services.kp_variants import Variant
from app.services.pricing_policy import load_policy_from_sqlite

BLENDER = Path(
    r"C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
)
ORDERS_DIR = LIBRARY_DIR / "orders"
TIERS = ("base", "standard", "comfort")
TIER_NAMES = {
    "base": "Стандарт",
    "standard": "Премиум",
    "comfort": "VIP",
}
ROLE_LABELS = {
    "ldsp": "Корпус",
    "facades": "Фасады",
    "edge": "Кромка",
    "hinges": "Петли",
    "drawers": "Ящики",
    "handles": "Ручки",
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _panel_role(material: str, thickness: float | None) -> str:
    text = str(material or "").casefold()
    if "ldsp" in text or "лдсп" in text:
        return "ldsp"
    if "f/" in text or "фасад" in text:
        return "facades_18" if (thickness or 0) >= 18 else "facades_16"
    if "ldvp" in text or "лдвп" in text or "хдф" in text or "hdf" in text:
        return "hdf"
    if "gls/" in text or "стекл" in text:
        return "glass"
    if "kb93" in text or "ppg108g" in text or "профил" in text:
        return "profile"
    return "other"


def _articles_by_role(config: dict[str, Any]) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for line in (config.get("procurement") or {}).get("lines") or []:
        role = line.get("role")
        if role == "facades":
            name = f"{line.get('price_name') or ''} {line.get('source') or ''}"
            role = "facades_16" if "16" in name else "facades_18"
        if role is None:
            name = f"{line.get('price_name') or ''} {line.get('source') or ''}"
            if "профил" in name.casefold() or "ppg108g" in name.casefold() or "kb93" in name.casefold():
                role = "profile"
        if role in {
            "ldsp", "facades_16", "facades_18", "hdf", "glass", "profile"
        } and role not in result and line.get("article"):
            result[role] = {
                "article": line.get("article"),
                "price_name": line.get("price_name"),
            }
    return result


def _materials_text(config: dict[str, Any]) -> str:
    selections = config.get("selections") or {}
    line_by_role: dict[str, dict] = {}
    for line in (config.get("procurement") or {}).get("lines") or []:
        role = str(line.get("role") or "")
        if role and role not in line_by_role and line.get("price_name"):
            line_by_role[role] = line
    parts = []
    for key, label in ROLE_LABELS.items():
        selected = selections.get(key) or {}
        name = selected.get("name")
        if name:
            article = selected.get("article")
            parts.append(
                f"{label}: {name}" + (f" ({article})" if article else "")
            )
        elif key in {"ldsp", "facades", "edge"} and key in line_by_role:
            line = line_by_role[key]
            text = f"{label}: {line.get('price_name')}"
            if line.get("article"):
                text += f" ({line.get('article')})"
            parts.append(text)
    return "; ".join(parts) or "Материалы уточняются"


def _modules_for_kp(order_input: dict[str, Any]) -> list[dict]:
    def _size(value: Any) -> Any:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return value
        return int(number) if number.is_integer() else number

    return [
        {
            "type": module.get("type"),
            "width": _size(module.get("width")),
            "depth": _size(module.get("depth")),
            "height": _size(module.get("height")),
            "quantity": module.get("quantity", 1),
            "facades": module.get("facades") or {},
            "drawers": module.get("drawers") or {},
        }
        for module in order_input.get("modules") or []
    ]


def _company() -> dict:
    return {
        "name": "ПРОМЕБЕЛЬ",
        "tagline": "качество и индивидуальность",
        "phone": settings.company_phone,
        "email": settings.company_email,
        "address": settings.company_address,
        "logo_path": (
            ROOT / settings.company_logo_path
            if settings.company_logo_path else None
        ),
        "requisites": [
            settings.company_legal_name,
            settings.company_legal_address,
            f"ИНН {settings.company_inn}",
            f"р/с {settings.company_account}",
            f"Банк {settings.company_bank}",
            f"БИК {settings.company_bik}",
            f"кор/с {settings.company_kor_account}",
        ],
    }


def build(order_id: str) -> dict[str, Any]:
    started = time.perf_counter()
    folder = ORDERS_DIR / order_id
    order_result = _load(folder / f"{order_id}_RESULT.json")
    if order_result.get("status") != "assembled":
        raise ValueError(f"заказ {order_id} не собран")
    plan = order_result["plan"]
    snapshot_id = str(
        order_result.get("b3d_sha256")
        or order_result.get("snapshot_id")
        or order_id
    )
    trees = _load(folder / f"{order_id}_TREE.json")
    order_input = _load(folder / f"{order_id}_INPUT.json")
    price_catalog = load_project_catalog()
    policy = load_policy_from_sqlite(ROOT / "data" / "furniture.db")

    configurations = {}
    geometries = {}
    variants = []
    config_files = []
    for tier in TIERS:
        config = detailing_from_b3d_trees(
            plan,
            trees,
            price_catalog=price_catalog,
            policy=policy,
            tier_key=tier,
            matches=library_price_matches(tier),
        )
        config = dict(config)
        config.update({
            "editable": True,
            "allowed_edits": [
                "selections.ldsp",
                "selections.facades",
                "selections.edge",
                "selections.hinges",
                "selections.drawers",
                "selections.handles",
            ],
            "configuration_id": f"{order_id}:{tier}",
            "order_id": order_id,
            "tier": tier,
            "display_name": config.get("name") or TIER_NAMES[tier],
            "geometry_source": order_result.get("tree_file"),
            "order_b3d": order_result.get("b3d_file"),
            "snapshot_id": snapshot_id,
        })
        config_path = folder / f"{order_id}_CONFIG_{tier.upper()}.json"
        config_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        config_files.append(
            str(config_path.relative_to(LIBRARY_DIR))
        )
        configurations[tier] = config
        geometries[tier] = {
            "name": config.get("display_name"),
            "articles": _articles_by_role(config),
        }

        financial = config.get("financial") or {}
        client_price = config.get("client_price") or {}
        procurement = config.get("procurement") or {}
        missing = procurement.get("missing") or []
        warnings = []
        if not client_price.get("available"):
            warnings.append(
                "цена клиенту заблокирована: "
                + "; ".join(client_price.get("blocking_reasons") or [])
            )
        if missing:
            warnings.append(
                f"без точной закупочной цены: {len(missing)} позиций"
            )
        variants.append(Variant(
            name=str(config.get("display_name") or TIER_NAMES[tier]),
            description=(
                f"Комплектация {TIER_NAMES[tier]}. "
                "Состав корпусов и габариты одинаковы; отличаются "
                "материалы, фасады, кромка и фурнитура."
            ),
            materials_text=_materials_text(config),
            final_cash=float(financial.get("final_cash") or 0),
            final_noncash=float(financial.get("final_noncash") or 0),
            cost_price=float(financial.get("purchase_known") or 0),
            modules=_modules_for_kp(order_input),
            warnings=warnings,
            id=f"{order_id}:{tier}",
            tier=tier,
            can_issue_kp=bool(client_price.get("available")),
            missing_prices=[
                str(item.get("source") or item)
                for item in missing
            ],
        ))

    geometry = {
        "project": order_id,
        "source_order_b3d": order_result.get("b3d_file"),
        "layout": "visual_rows",
        "visual_offsets_mm": {},
        "modules": [
            {
                "id": module_id,
                "panels": [
                    {
                        "name": panel.get("name"),
                        "material": panel.get("material"),
                        "role": _panel_role(
                            panel.get("material"), panel.get("t")
                        ),
                        "bounds_mm": panel.get("bounds"),
                    }
                    for panel in tree.get("panels") or []
                    if panel.get("bounds")
                ],
                "handles": [
                    {
                        "name": leaf.get("name"),
                        "bounds_mm": leaf.get("bounds"),
                    }
                    for leaf in tree.get("leaves") or []
                    if "Ручка" in str(leaf.get("name") or "")
                    and leaf.get("bounds")
                ],
            }
            for module_id, tree in trees.items()
        ],
        "tiers": geometries,
    }
    # Клиентская визуализация: верхние модули ставим над нижними, а не
    # в одну линию. Деталировка и смета остаются из фактического B3D.
    specs_by_id = {
        spec["id"]: spec for spec in order_result.get("specs") or []
    }
    input_by_id = {
        module["id"]: module
        for module in order_input.get("modules") or []
    }
    upper_types = {"upper", "upper_base", "upper_glass"}
    cursor_lower = 0.0
    cursor_upper = 0.0
    for module_geometry in geometry["modules"]:
        module_id = module_geometry["id"]
        module_input = input_by_id.get(module_id) or {}
        spec = specs_by_id.get(module_id) or {}
        width = float(module_input.get("width") or 0)
        if module_input.get("type") in upper_types:
            visual_x = cursor_upper
            visual_y = 820.0
            cursor_upper += width
        else:
            visual_x = cursor_lower
            visual_y = 0.0
            cursor_lower += width
        dx = visual_x - float(spec.get("x") or 0)
        dy = visual_y - float(spec.get("y") or 0)
        geometry["visual_offsets_mm"][module_id] = {
            "x": round(dx, 2), "y": round(dy, 2),
        }
        for panel in module_geometry["panels"]:
            bounds = panel.get("bounds_mm") or {}
            minimum = bounds.get("min") or [0, 0, 0]
            maximum = bounds.get("max") or [0, 0, 0]
            panel["bounds_mm"] = {
                "min": [
                    minimum[0] + dx, minimum[1] + dy, minimum[2],
                ],
                "max": [
                    maximum[0] + dx, maximum[1] + dy, maximum[2],
                ],
            }
        for handle in module_geometry.get("handles") or []:
            bounds = handle.get("bounds_mm") or {}
            minimum = bounds.get("min") or [0, 0, 0]
            maximum = bounds.get("max") or [0, 0, 0]
            handle["bounds_mm"] = {
                "min": [
                    minimum[0] + dx, minimum[1] + dy, minimum[2],
                ],
                "max": [
                    maximum[0] + dx, maximum[1] + dy, maximum[2],
                ],
            }
    geometry_path = folder / f"{order_id}_BLENDER_GEOMETRY.json"
    geometry_path.write_text(
        json.dumps(geometry, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    blender_started = time.perf_counter()
    blend_path = folder / f"{order_id}_CONFIGURATIONS.blend"
    preview_dir = folder / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    if not BLENDER.is_file():
        raise FileNotFoundError(f"Blender не найден: {BLENDER}")
    process = subprocess.run(
        [
            str(BLENDER), "--background", "--python",
            str(ROOT / "scripts" / "build_order_blender.py"), "--",
            str(geometry_path), str(blend_path), str(preview_dir),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        check=False,
    )
    if process.returncode != 0:
        raise RuntimeError(
            "Blender не собрал сцену: "
            + (process.stderr or process.stdout)[-2000:]
        )
    previews = {
        tier: str((preview_dir / f"{order_id}_{tier}.png").relative_to(
            LIBRARY_DIR
        ))
        for tier in TIERS
    }
    preview_paths = [
        preview_dir / f"{order_id}_{tier}.png"
        for tier in TIERS
        if (preview_dir / f"{order_id}_{tier}.png").is_file()
    ]
    blender_seconds = round(
        time.perf_counter() - blender_started, 3
    )

    conditions = commercial_conditions(14)
    blocked = [variant for variant in variants if not variant.can_issue_kp]
    if blocked:
        conditions.insert(
            0,
            "Предварительное предложение: не все закупочные позиции "
            "подтверждены, поэтому суммы являются диагностическими и "
            "фиксируются после подтверждения цен.",
        )
    kp_started = time.perf_counter()
    variant_images = {
        f"{order_id}:{tier}": str(
            preview_dir / f"{order_id}_{tier}.png"
        )
        for tier in TIERS
    }
    kp_docx_path = folder / f"{order_id}_KP.docx"
    kp_docx_path.write_bytes(build_kp_docx(
        variants=variants,
        company=_company(),
        kp_date=date.today(),
        valid_until=date.today() + timedelta(days=14),
        client=f"Заказ {order_id}",
        conditions=conditions,
        images=[str(path) for path in preview_paths],
        variant_images=variant_images,
        order_id=order_id,
        snapshot_id=snapshot_id,
        preliminary=bool(blocked),
    ))
    kp_pdf_path = folder / f"{order_id}_KP.pdf"
    kp_pdf_path = Path(build_kp_pdf(
        kp_pdf_path,
        client=f"Заказ {order_id}",
        variants=variants,
        company=_company(),
        validity_days=14,
        conditions=conditions,
        images=[str(path) for path in preview_paths],
        variant_images=variant_images,
        order_id=order_id,
        snapshot_id=snapshot_id,
        preliminary=bool(blocked),
    ))
    kp_seconds = round(time.perf_counter() - kp_started, 3)

    result = {
        "order_id": order_id,
        "snapshot_id": snapshot_id,
        "status": "ready" if not blocked else "preliminary_blocked_prices",
        "generated_at": datetime.now(UTC).isoformat(),
        "same_geometry": True,
        "configurations": [
            {
                "tier": tier,
                "name": configurations[tier].get("display_name"),
                "file": config_files[index],
                "final_cash": configurations[tier]["financial"].get(
                    "final_cash"
                ),
                "final_noncash": configurations[tier]["financial"].get(
                    "final_noncash"
                ),
                "client_price_available": bool(
                    (configurations[tier].get("client_price") or {}).get(
                        "available"
                    )
                ),
                "missing_count": len(
                    (configurations[tier].get("procurement") or {}).get(
                        "missing"
                    ) or []
                ),
            }
            for index, tier in enumerate(TIERS)
        ],
        "blender": {
            "executable": str(BLENDER),
            "blend_file": str(blend_path.relative_to(LIBRARY_DIR)),
            "geometry_file": str(
                geometry_path.relative_to(LIBRARY_DIR)
            ),
            "previews": previews,
            "seconds": blender_seconds,
        },
        "client_kp": {
            "docx": str(kp_docx_path.relative_to(LIBRARY_DIR)),
            "pdf": str(kp_pdf_path.relative_to(LIBRARY_DIR)),
            "conditions": conditions,
            "seconds": kp_seconds,
        },
        "timings": {
            "total": round(time.perf_counter() - started, 3),
            "blender": blender_seconds,
            "kp": kp_seconds,
        },
    }
    (folder / f"{order_id}_CLIENT_KP_RESULT.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--order", default="E2E-01")
    args = parser.parse_args()
    result = build(args.order)
    print(json.dumps({
        "order_id": result["order_id"],
        "status": result["status"],
        "configurations": result["configurations"],
        "kp_pdf": result["client_kp"]["pdf"],
        "timings": result["timings"],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
