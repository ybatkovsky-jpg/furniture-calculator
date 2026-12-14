"""Единый путь «конструкция → снимок → смета → визуализация» для БАЗИС.

Здесь нет нового расчётного ядра. Модуль связывает существующие:

* `build_variant_tree` — перестраивает геометрию комплектации и один раз
  выбирает материалы/артикулы;
* `tree_to_spec` — получает деталировку именно перестроенной конструкции;
* `build_blender_geometry` — готовит визуализацию из той же конструкции;
* `tier_estimate` — считает закупку и финансы существующим ядром.

Снимок комплектации неизменяем: после записи файл не перезаписывается, а
пять доменных блоков (конструкция, спецификация, прайс, политика,
визуализация) и все параметры расчёта (комплектация, job_id, selections,
hardware_counts и версия схемы) защищены SHA-256. Расчёт из снимка
использует только зафиксированные выборы и не обращается к БД/каталогу
заново.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services.bazis_blender_geometry import (
    build_blender_geometry,
    validate_geometry_against_tree,
)
from app.services.bazis_spec import BazisSpec
from app.services.bazis_tier_estimate import (
    panel_role,
    select_tier,
    tier_estimate,
)
from app.services.bazis_tree_import import tree_to_spec
from app.services.bazis_variant_construction import build_variant_tree
from app.services.financial_policy import policy_fingerprint
from app.services.pricing_policy import coerce_policy
from app.services.variant_catalog import (
    Selection,
    canonical_entries,
    load_catalog,
)

SCHEMA_VERSION = "bazis-order-snapshot-1.1"


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def prepare_kitchen_tree(tree: dict) -> dict:
    """Единственная точка применения компоновки тестовой кухни."""
    from app.services.bazis_kitchen_layout import apply_kitchen_layout

    return apply_kitchen_layout(tree)


def _selection_payload(selections: dict[str, Selection]) -> dict[str, dict]:
    payload: dict[str, dict] = {}
    for role, selection in selections.items():
        payload[role] = {
            "entry": selection.entry.as_dict() if selection.entry else None,
            "compatibility": selection.compatibility,
            "matched_by": selection.matched_by,
            "warnings": list(selection.warnings),
            "rejected": list(selection.rejected),
        }
    return payload


def _selection_from_payload(role: str, payload: dict) -> Selection:
    row = payload.get("entry")
    entry = canonical_entries([row], role)[0] if row else None
    return Selection(
        entry=entry,
        compatibility=str(payload.get("compatibility") or "missing"),
        matched_by=str(payload.get("matched_by") or ""),
        warnings=tuple(payload.get("warnings") or ()),
        rejected=tuple(payload.get("rejected") or ()),
    )


def _spec_from_dict(payload: dict) -> BazisSpec:
    return BazisSpec(
        project=deepcopy(payload.get("project") or {}),
        products=deepcopy(payload.get("products") or []),
        warnings=list(payload.get("warnings") or []),
    )


def build_snapshot(
    tree: dict,
    tier_key: str,
    *,
    catalog: dict[str, list[dict]],
    policy: Any,
    job_id: str = "kitchen",
) -> dict[str, Any]:
    """Собрать неизменяемый снимок одной комплектации.

    Подбор материалов выполняется ровно один раз. Вариантная конструкция,
    спецификация, геометрия и закупка используют этот же выбор.
    """
    if tier_key not in {"base", "standard", "comfort"}:
        raise ValueError(f"неизвестная комплектация: {tier_key}")
    frozen_catalog = deepcopy(catalog)
    frozen_policy = coerce_policy(deepcopy(policy))
    selections = select_tier(
        frozen_catalog, tier_key, facade_thickness_mm=None
    )
    variant_tree, construction = build_variant_tree(
        tree, tier_key, frozen_catalog, selections=selections
    )
    spec = tree_to_spec(variant_tree)
    geometry = build_blender_geometry(variant_tree)
    errors = validate_geometry_against_tree(geometry, variant_tree)
    geometry.setdefault("summary", {})["bounds_validation_errors"] = len(errors)
    geometry["summary"]["bounds_validation_messages"] = errors
    hardware_counts = {
        "hinges": int(construction["hinges"]["quantity"]),
        "handles": int(construction["handles"]["quantity"]),
    }
    spec_payload = spec.as_dict()
    policy_payload = frozen_policy.as_dict()
    construction_block = {
        "tree": variant_tree,
        "metadata": construction,
    }
    price_block = {
        "catalog": frozen_catalog,
        "catalog_sha256": sha256_json(frozen_catalog),
    }
    policy_block = {
        "policy": policy_payload,
        "fingerprint": policy_fingerprint(frozen_policy),
    }
    visualization_block = {
        "geometry": geometry,
        "geometry_sha256": sha256_json(geometry),
    }
    hashes = {
        "construction": sha256_json(construction_block),
        "spec": sha256_json(spec_payload),
        "price": sha256_json(price_block),
        "policy": sha256_json(policy_block),
        "visualization": sha256_json(visualization_block),
    }
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "tier": tier_key,
        "job_id": str(job_id),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "selections": _selection_payload(selections),
        "hardware_counts": hardware_counts,
        "construction": construction_block,
        "spec": spec_payload,
        "price": price_block,
        "policy": policy_block,
        "visualization": visualization_block,
        "hashes": hashes,
        "snapshot_id": sha256_json(hashes),
        "production_verified": False,
    }
    # Параметры расчёта лежат вне доменных блоков, но влияют на результат:
    # подмена tier/selections/hardware_counts не должна обходить проверку.
    hashes["parameters"] = sha256_json(_calculation_parameters(snapshot))
    snapshot["snapshot_id"] = sha256_json(hashes)
    return snapshot


_PARAMETER_FIELDS = (
    "schema_version",
    "tier",
    "job_id",
    "selections",
    "hardware_counts",
    "production_verified",
)


def _calculation_parameters(snapshot: dict) -> dict:
    """Все внеблочные параметры, от которых зависит расчёт снимка."""
    return {field: deepcopy(snapshot.get(field)) for field in _PARAMETER_FIELDS}


def compute_snapshot_hashes(snapshot: dict) -> tuple[dict[str, str], str]:
    hashes = {
        "construction": sha256_json(snapshot["construction"]),
        "spec": sha256_json(snapshot["spec"]),
        "price": sha256_json(snapshot["price"]),
        "policy": sha256_json(snapshot["policy"]),
        "visualization": sha256_json(snapshot["visualization"]),
        "parameters": sha256_json(_calculation_parameters(snapshot)),
    }
    return hashes, sha256_json(hashes)


def verify_snapshot(snapshot: dict) -> None:
    """Проверить, что снимок не изменён после создания."""
    hashes, snapshot_id = compute_snapshot_hashes(snapshot)
    if hashes != snapshot.get("hashes"):
        raise ValueError("снимок изменён: хеши блоков не совпадают")
    if snapshot_id != snapshot.get("snapshot_id"):
        raise ValueError("снимок изменён: snapshot_id не совпадает")


def write_snapshot(snapshot: dict, directory: str | Path) -> Path:
    """Записать снимок эксклюзивно: существующий файл не перезаписывается."""
    verify_snapshot(snapshot)
    target_dir = Path(directory)
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"snapshot_{snapshot['tier']}.json"
    text = json.dumps(snapshot, ensure_ascii=False, indent=1)
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
    except FileExistsError as exc:
        raise FileExistsError(
            f"снимок уже существует и не перезаписывается: {path}"
        ) from exc
    return path


def load_snapshot(path: str | Path) -> dict:
    snapshot = json.loads(Path(path).read_text(encoding="utf-8"))
    verify_snapshot(snapshot)
    return snapshot


def ensure_snapshot(snapshot: dict, directory: str | Path) -> Path:
    """Записать снимок или убедиться, что на диске лежит тот же неизменный."""
    verify_snapshot(snapshot)
    path = Path(directory) / f"snapshot_{snapshot['tier']}.json"
    if path.exists():
        existing = load_snapshot(path)
        if existing.get("snapshot_id") != snapshot.get("snapshot_id"):
            raise FileExistsError(
                "снимок уже существует с другим содержимым; "
                f"перезапись запрещена: {path}"
            )
        return path
    return write_snapshot(snapshot, directory)


def estimate_from_snapshot(snapshot: dict) -> dict[str, Any]:
    """Посчитать комплектацию только по снимку, без повторного подбора."""
    verify_snapshot(snapshot)
    selections = {
        role: _selection_from_payload(role, payload)
        for role, payload in (snapshot.get("selections") or {}).items()
    }
    spec = _spec_from_dict(snapshot["spec"])
    policy = coerce_policy(deepcopy(snapshot["policy"]["policy"]))
    catalog = deepcopy(snapshot["price"]["catalog"])
    row = tier_estimate(
        spec,
        tier_key=snapshot["tier"],
        catalog=catalog,
        hardware_counts=dict(snapshot.get("hardware_counts") or {}),
        job_id=str(snapshot.get("job_id") or "kitchen"),
        selections=selections,
        policy=policy,
    )
    row["snapshot_id"] = snapshot["snapshot_id"]
    row["snapshot_hashes"] = deepcopy(snapshot["hashes"])
    return row


def _article_maps(snapshot: dict, estimate: dict) -> dict:
    """Артикулы CAD, закупки и геометрии визуализации по ролям."""
    cad: dict[str, set[str]] = {}
    tree = snapshot["construction"]["tree"]

    def add(bucket: dict[str, set[str]], role: str, article: Any) -> None:
        if article:
            bucket.setdefault(str(role), set()).add(str(article))

    for obj in tree.get("objects") or []:
        material = obj.get("variant_material")
        if isinstance(material, dict):
            role = panel_role(str(obj.get("material") or "")) or "material"
            add(cad, role, material.get("article"))
        hardware = obj.get("variant_hardware")
        if isinstance(hardware, dict):
            role = {
                "hinge": "hinges", "handle": "handles",
            }.get(str(hardware.get("kind") or ""), str(hardware.get("kind") or "hardware"))
            add(cad, role, hardware.get("article"))
        for butt in obj.get("butts") or []:
            edge = butt.get("variant_edge") if isinstance(butt, dict) else None
            if (isinstance(edge, dict)
                    and edge.get("status") in ("tier_article", "compatible_article")):
                add(cad, "edge", edge.get("article"))

    procurement: dict[str, set[str]] = {}
    for line in estimate.get("procurement", {}).get("lines") or []:
        add(procurement, str(line.get("role") or "material"), line.get("article"))

    render: dict[str, set[str]] = {}
    geometry = snapshot["visualization"]["geometry"]
    for panel in geometry.get("panels") or []:
        material = panel.get("material") or {}
        role = panel_role(str(material.get("cad_material") or "")) or "material"
        add(render, role, material.get("article"))
        for edge in panel.get("edges") or []:
            add(render, "edge", edge.get("article"))
    for proxy in geometry.get("hardware_proxies") or []:
        role = {
            "hinge": "hinges", "handle": "handles",
        }.get(str(proxy.get("kind") or ""), str(proxy.get("kind") or "hardware"))
        add(render, role, proxy.get("article"))

    roles = sorted(set(cad) | set(procurement) | set(render))
    rows = []
    for role in roles:
        for article in sorted(set(cad.get(role, ())) | set(procurement.get(role, ()))
                               | set(render.get(role, ()))):
            rows.append({
                "role": role,
                "article": article,
                "in_cad": article in cad.get(role, set()),
                "in_procurement": article in procurement.get(role, set()),
                "in_render_geometry": article in render.get(role, set()),
            })
    return {
        "rows": rows,
        "fully_matched": all(
            row["in_cad"] and row["in_procurement"] and row["in_render_geometry"]
            for row in rows
        ),
        "cad_roles": {key: sorted(value) for key, value in cad.items()},
        "procurement_roles": {
            key: sorted(value) for key, value in procurement.items()
        },
        "render_roles": {key: sorted(value) for key, value in render.items()},
    }


def article_crosswalk(snapshot: dict, estimate: dict) -> dict:
    return _article_maps(snapshot, estimate)


def run_tier(
    tree: dict,
    tier_key: str,
    *,
    catalog: dict[str, list[dict]],
    policy: Any,
    job_id: str = "kitchen",
) -> tuple[dict, dict, dict]:
    """Снимок → смета → проверка артикулов для одной комплектации."""
    snapshot = build_snapshot(
        tree, tier_key, catalog=catalog, policy=policy, job_id=job_id
    )
    estimate = estimate_from_snapshot(snapshot)
    crosswalk = article_crosswalk(snapshot, estimate)
    return snapshot, estimate, crosswalk


__all__ = [
    "SCHEMA_VERSION",
    "article_crosswalk",
    "build_snapshot",
    "canonical_json",
    "compute_snapshot_hashes",
    "estimate_from_snapshot",
    "ensure_snapshot",
    "load_catalog",
    "load_snapshot",
    "prepare_kitchen_tree",
    "run_tier",
    "sha256_json",
    "verify_snapshot",
    "write_snapshot",
]
