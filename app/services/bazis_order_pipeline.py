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
            role = panel_role(
                str(obj.get("material") or ""), obj.get("thickness"),
                str(obj.get("name") or ""),
            ) or "material"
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
        role = panel_role(
            str(material.get("cad_material") or ""), panel.get("thickness_mm"),
            str(panel.get("name") or ""),
        ) or "material"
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
    result = _article_maps(snapshot, estimate)
    parts = part_crosswalk(snapshot, estimate)
    result["parts"] = parts
    result["fully_matched_by_part"] = parts["fully_matched"]
    return result


def _same_number(left: Any, right: Any, tolerance: float = 0.01) -> bool:
    if left is None or right is None:
        return False
    try:
        return abs(float(left) - float(right)) <= tolerance
    except (TypeError, ValueError):
        return False


def _same_dimensions(left: Any, right: Any, tolerance: float = 0.01) -> bool:
    if left is None and right is None:
        return True
    if not isinstance(left, (list, tuple)) or not isinstance(right, (list, tuple)):
        return False
    if len(left) != len(right):
        return False
    return all(_same_number(a, b, tolerance) for a, b in zip(left, right))


def _procurement_quantity(value: Any) -> float | None:
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def _compare_article(
    side: dict, expected: dict, issues: list[str], label: str
) -> None:
    if side.get("article") != expected.get("article"):
        issues.append(f"{label}: артикул {side.get('article')!r} != {expected.get('article')!r}")
    if side.get("price_item_id") != expected.get("price_item_id"):
        issues.append(
            f"{label}: price_item_id {side.get('price_item_id')!r} "
            f"!= {expected.get('price_item_id')!r}"
        )


def _part_row(*, part_id: str, kind: str, name: str, role: str,
              cad: dict, bom: dict, procurement: dict,
              visualization: dict) -> dict:
    issues: list[str] = []
    if cad.get("article") is None:
        issues.append("CAD: артикул не назначен")
    _compare_article(bom, cad, issues, "BOM")
    _compare_article(procurement, cad, issues, "закупка")
    _compare_article(visualization, cad, issues, "визуализация")
    if not _same_dimensions(bom.get("dimensions_mm"), cad.get("dimensions_mm")):
        issues.append(
            f"BOM: размеры {bom.get('dimensions_mm')} != {cad.get('dimensions_mm')}"
        )
    if not _same_dimensions(
        visualization.get("dimensions_mm"), cad.get("dimensions_mm")
    ):
        issues.append(
            f"визуализация: размеры {visualization.get('dimensions_mm')} "
            f"!= {cad.get('dimensions_mm')}"
        )
    if not bom.get("present"):
        issues.append("BOM: деталь отсутствует в спецификации")
    if not procurement.get("found"):
        issues.append("закупка: строка не найдена")
        for missing in procurement.get("missing") or []:
            issues.append(
                f"закупка: {missing.get('reason')} ({missing.get('category')})"
            )
    if not visualization.get("present"):
        issues.append("визуализация: деталь отсутствует в геометрии")
    if procurement.get("unit_match") is False:
        issues.append(
            f"закупка: единица {procurement.get('unit')!r} "
            f"не соответствует {procurement.get('expected_units')}"
        )
    if procurement.get("quantity_match") is False:
        issues.append(
            f"закупка: количество {procurement.get('quantity')!r} "
            f"!= ожидаемому {procurement.get('expected_quantity')!r}"
        )
    if bom.get("quantity_match") is False:
        issues.append(
            f"BOM: количество {bom.get('quantity')!r} != {cad.get('quantity')!r}"
        )
    if visualization.get("quantity_match") is False:
        issues.append(
            f"визуализация: количество {visualization.get('quantity')!r} "
            f"!= {cad.get('quantity')!r}"
        )
    return {
        "part_id": part_id,
        "kind": kind,
        "name": name,
        "role": role,
        "cad": cad,
        "bom": bom,
        "procurement": procurement,
        "visualization": visualization,
        "issues": issues,
        "all_match": not issues,
    }


def part_crosswalk(snapshot: dict, estimate: dict) -> dict:
    """Поэлементная сверка CAD → BOM → закупка → визуализация.

    Проверяются идентификатор детали, артикул/позиция прайса, количество,
    размеры и единица измерения. Для листа раскроя количество агрегировано
    по нескольким деталям, поэтому для такой строки фиксируется
    ``quantity_match=None`` и ``quantity_basis``.
    """
    tree = snapshot["construction"]["tree"]
    objects = list(tree.get("objects") or [])
    spec_panels: dict[str, dict] = {}
    spec_hardware: dict[str, list[dict]] = {}
    for product in (snapshot.get("spec") or {}).get("products") or []:
        for panel in product.get("panels") or []:
            key = str(panel.get("source_path") or panel.get("source_index"))
            spec_panels[key] = panel
        for row in product.get("extra_materials") or []:
            role = str(row.get("cad_source") or "")
            if not role:
                name = str(row.get("name") or "").casefold()
                role = "hinges" if "петл" in name else "handles" if "ручк" in name else ""
            if role:
                spec_hardware.setdefault(role, []).append(row)

    lines = list((estimate.get("procurement") or {}).get("lines") or [])
    lines_by_ref: dict[str, list[dict]] = {}
    for line in lines:
        for ref in line.get("source_refs") or []:
            lines_by_ref.setdefault(str(ref), []).append(line)
    missing_by_ref: dict[str, list[dict]] = {}
    for item in estimate.get("missing") or []:
        for ref in item.get("source_refs") or []:
            missing_by_ref.setdefault(str(ref), []).append(item)
    assignments_by_ref: dict[tuple[str, str], dict] = {}
    hardware_assignments: dict[str, dict] = {}
    for assignment in estimate.get("assignments") or []:
        kind = str(assignment.get("kind") or "")
        ref = str(assignment.get("source_ref") or "")
        assignments_by_ref[(kind, ref)] = assignment
        if kind == "hardware":
            hardware_assignments[str(assignment.get("role") or "")] = assignment

    geometry = (snapshot.get("visualization") or {}).get("geometry") or {}
    render_panels: dict[str, dict] = {}
    for panel in geometry.get("panels") or []:
        if panel.get("decorative_context"):
            continue
        key = str(panel.get("path") or panel.get("id") or "")
        if key:
            render_panels[key] = panel
    render_hardware: dict[str, list[dict]] = {}
    for proxy in geometry.get("hardware_proxies") or []:
        role = "hinges" if proxy.get("kind") == "hinge" else (
            "handles" if proxy.get("kind") == "handle" else str(proxy.get("kind") or "")
        )
        render_hardware.setdefault(role, []).append(proxy)

    rows: list[dict] = []

    def procurement_block(
        part_lines: list[dict], *, expected_units: set[str],
        expected_quantity: float | None, missing_ref: str,
    ) -> dict:
        line = part_lines[0] if part_lines else None
        result = {
            "found": line is not None,
            "line_count": len(part_lines),
            "article": line.get("article") if line else None,
            "price_item_id": line.get("price_item_id") if line else None,
            "quantity": _procurement_quantity(line.get("quantity")) if line else None,
            "unit": line.get("unit") if line else None,
            "quantity_basis": line.get("quantity_basis") if line else None,
            "expected_units": sorted(expected_units),
            "expected_quantity": expected_quantity,
            "unit_match": (
                line is not None and line.get("unit") in expected_units
            ),
            "quantity_match": None,
            "missing": missing_by_ref.get(missing_ref, []),
        }
        if line is not None:
            basis = str(line.get("quantity_basis") or "")
            quantity = result["quantity"]
            if basis == "geometric_sheet_nesting":
                # Количество листов относится ко всем деталям группы.
                result["quantity_match"] = bool(
                    quantity is not None and quantity > 0
                    and missing_ref in {
                        str(ref) for ref in line.get("source_refs") or []
                    }
                )
            elif expected_quantity is not None:
                result["quantity_match"] = _same_number(
                    quantity, expected_quantity, 0.011
                )
        return result

    for obj in objects:
        if not isinstance(obj, dict):
            continue
        path = str(obj.get("path") or "")
        name = str(obj.get("name") or "")
        variant_material = obj.get("variant_material")
        is_panel = (
            isinstance(obj.get("w"), (int, float))
            and isinstance(obj.get("h"), (int, float))
            and isinstance(obj.get("thickness"), (int, float))
            and float(obj.get("thickness") or 0) > 0
        )
        if is_panel and variant_material is not None or (
            is_panel and path in spec_panels
        ):
            material = variant_material if isinstance(variant_material, dict) else {}
            w = float(obj.get("w"))
            h = float(obj.get("h"))
            thickness = float(obj.get("thickness"))
            quantity = 1
            role = panel_role(
                str(obj.get("material") or ""), obj.get("thickness"),
                str(obj.get("name") or ""),
            ) or "material"
            cad = {
                "id": path, "article": material.get("article"),
                "price_item_id": material.get("item_id"),
                "quantity": quantity, "unit": "шт",
                "dimensions_mm": [w, h, thickness],
                "material": obj.get("material"),
            }
            spec = spec_panels.get(path)
            panel_assignment = assignments_by_ref.get(("panel", path)) or {}
            bom = {
                "present": spec is not None,
                "article": panel_assignment.get("article"),
                "price_item_id": panel_assignment.get("price_item_id"),
                "quantity": (spec or {}).get("quantity"),
                "unit": "шт",
                "dimensions_mm": [
                    (spec or {}).get("length_mm"),
                    (spec or {}).get("width_mm"),
                    (spec or {}).get("thickness_mm"),
                ] if spec else None,
                "material": panel_assignment.get("name")
                or (spec or {}).get("material"),
            }
            bom["quantity_match"] = _same_number(bom["quantity"], quantity)
            part_lines = lines_by_ref.get(path, [])
            line = part_lines[0] if part_lines else None
            expected_quantity = None
            if line is not None:
                if (
                    line.get("unit") == "м²"
                    or line.get("quantity_basis") == "rectangular_blank_area"
                    or role == "facades"
                ):
                    expected_quantity = w * h * quantity / 1_000_000
                elif line.get("unit") == "м":
                    expected_quantity = None
            procurement = procurement_block(
                part_lines,
                expected_units={"лист", "м²"},
                expected_quantity=expected_quantity,
                missing_ref=path,
            )
            if line is not None and (
                line.get("unit") == "м²"
                or line.get("quantity_basis") == "rectangular_blank_area"
                or role == "facades"
            ):
                procurement["dimensions_match"] = _same_dimensions(
                    [w, h], [spec.get("length_mm"), spec.get("width_mm")] if spec else None
                )
            spec_panel = spec
            vis = render_panels.get(path)
            vis_material = (vis or {}).get("material") or {}
            visualization = {
                "present": vis is not None,
                "id": (vis or {}).get("id"),
                "article": vis_material.get("article"),
                "price_item_id": vis_material.get("price_item_id"),
                "quantity": 1 if vis is not None else None,
                "unit": "шт",
                "dimensions_mm": [
                    (vis or {}).get("width_mm"),
                    (vis or {}).get("height_mm"),
                    (vis or {}).get("thickness_mm"),
                ] if vis else None,
            }
            visualization["quantity_match"] = _same_number(
                visualization["quantity"], quantity
            )
            rows.append(_part_row(
                part_id=path, kind="panel", name=name, role=role,
                cad=cad, bom=bom, procurement=procurement,
                visualization=visualization,
            ))
            # Кромки этой панели.
            contour = obj.get("contour") or []
            spec_edges = {
                edge.get("side"): edge
                for edge in (spec_panel or {}).get("edges") or []
            }
            vis_edges = {
                edge.get("side"): edge
                for edge in (vis or {}).get("edges") or []
            }
            for butt in obj.get("butts") or []:
                if not isinstance(butt, dict):
                    continue
                annotation = butt.get("variant_edge")
                if not isinstance(annotation, dict) or annotation.get("status") not in (
                    "tier_article", "compatible_article"
                ):
                    continue
                side = butt.get("elem")
                edge_ref = f"{path}:edge:{side}"
                length = None
                if isinstance(side, int) and 0 <= side < len(contour):
                    item = contour[side]
                    if isinstance(item, dict):
                        length = item.get("len")
                edge_width = annotation.get("width_mm")
                edge_thickness = annotation.get("thickness_mm")
                cad_edge = {
                    "id": edge_ref, "article": annotation.get("article"),
                    "price_item_id": annotation.get("item_id"),
                    "quantity": quantity, "unit": "шт",
                    "dimensions_mm": [length, edge_width, edge_thickness],
                    "length_mm": length,
                }
                spec_edge = spec_edges.get(side) or {}
                annotation_bom = spec_edge.get("variant_edge") or {}
                edge_assignment = assignments_by_ref.get(
                    ("edge", edge_ref)
                ) or {}
                bom_edge = {
                    "present": bool(spec_edge),
                    "article": edge_assignment.get("article")
                    or annotation_bom.get("article"),
                    "price_item_id": edge_assignment.get("price_item_id"),
                    "quantity": quantity,
                    "unit": "шт",
                    "dimensions_mm": [
                        spec_edge.get("length_mm"),
                        spec_edge.get("width_mm") or annotation_bom.get("width_mm"),
                        spec_edge.get("thickness_mm")
                        or annotation_bom.get("thickness_mm"),
                    ] if spec_edge else None,
                }
                bom_edge["quantity_match"] = _same_number(
                    bom_edge["quantity"], quantity
                )
                expected_edge = (
                    float(length) * quantity / 1000
                    if isinstance(length, (int, float)) else None
                )
                procurement_edge = procurement_block(
                    lines_by_ref.get(edge_ref, []),
                    expected_units={"м"},
                    expected_quantity=expected_edge,
                    missing_ref=edge_ref,
                )
                vis_edge = vis_edges.get(side) or {}
                vis_edge_dims = [
                    vis_edge.get("length_mm"),
                    vis_edge.get("width_mm"),
                    vis_edge.get("thickness_mm"),
                ] if vis_edge else None
                visualization_edge = {
                    "present": bool(vis_edge),
                    "id": f"{path}:edge:{side}",
                    "article": vis_edge.get("article"),
                    "price_item_id": vis_edge.get("price_item_id"),
                    "quantity": quantity,
                    "unit": "шт",
                    "dimensions_mm": vis_edge_dims,
                }
                visualization_edge["quantity_match"] = _same_number(
                    visualization_edge["quantity"], quantity
                )
                rows.append(_part_row(
                    part_id=edge_ref, kind="edge", name=f"{name}: кромка {side}",
                    role="edge", cad=cad_edge, bom=bom_edge,
                    procurement=procurement_edge,
                    visualization=visualization_edge,
                ))
            continue
        if isinstance(obj.get("variant_hardware"), dict):
            continue

    # Фурнитура — одна строка на роль с перечнем идентификаторов CAD-объектов.
    hardware_groups: dict[str, list[dict]] = {}
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        hardware = obj.get("variant_hardware")
        if not isinstance(hardware, dict):
            continue
        role = {"hinge": "hinges", "handle": "handles"}.get(
            str(hardware.get("kind") or ""), str(hardware.get("kind") or "")
        )
        hardware_groups.setdefault(role, []).append(obj)
    for role, group in sorted(hardware_groups.items()):
        paths = sorted(str(obj.get("path") or "") for obj in group)
        articles = sorted({
            str((obj.get("variant_hardware") or {}).get("article"))
            for obj in group
        })
        item_ids = sorted({
            (obj.get("variant_hardware") or {}).get("item_id")
            for obj in group
        }, key=str)
        article = articles[0] if len(articles) == 1 else None
        item_id = item_ids[0] if len(item_ids) == 1 else None
        count = len(group)
        cad = {
            "id": f"hardware:{role}", "part_ids": paths,
            "article": article, "price_item_id": item_id,
            "quantity": count, "unit": "шт", "dimensions_mm": None,
            "articles": articles,
        }
        spec_rows = spec_hardware.get(role, [])
        hardware_assignment = hardware_assignments.get(role)
        spec_quantity = sum(
            int(float(row.get("quantity") or 0)) for row in spec_rows
        )
        spec_article = None
        spec_item_id = None
        if hardware_assignment is not None:
            spec_article = hardware_assignment.get("article")
            spec_item_id = hardware_assignment.get("price_item_id")
            spec_quantity = int(
                float(hardware_assignment.get("quantity") or 0)
            )
        elif spec_rows:
            spec_article = spec_rows[0].get("code")
            spec_item_id = spec_rows[0].get("price_item_id")
        bom_present = bool(spec_rows) or hardware_assignment is not None
        bom = {
            "present": bom_present,
            "article": spec_article,
            "price_item_id": spec_item_id,
            "quantity": spec_quantity if bom_present else None,
            "unit": "шт",
            "dimensions_mm": None,
        }
        bom["quantity_match"] = _same_number(bom["quantity"], count)
        role_lines = [line for line in lines if line.get("role") == role]
        procurement = procurement_block(
            role_lines,
            expected_units={"шт"},
            expected_quantity=float(count),
            missing_ref=f"hardware:{role}",
        )
        proxies = render_hardware.get(role, [])
        proxy_paths = sorted(str(proxy.get("path") or "") for proxy in proxies)
        proxy_articles = sorted({
            str(proxy.get("article")) for proxy in proxies
        })
        visualization = {
            "present": bool(proxies),
            "id": f"hardware:{role}",
            "part_ids": proxy_paths,
            "article": proxy_articles[0] if len(proxy_articles) == 1 else None,
            "price_item_id": (
                proxies[0].get("price_item_id") if proxies else None
            ),
            "quantity": len(proxies) if proxies else None,
            "unit": "шт",
            "dimensions_mm": None,
        }
        visualization["quantity_match"] = _same_number(
            visualization["quantity"], count
        )
        if proxy_paths != paths:
            visualization["paths_match"] = False
        row = _part_row(
            part_id=f"hardware:{role}", kind="hardware",
            name=str(role), role=role, cad=cad, bom=bom,
            procurement=procurement, visualization=visualization,
        )
        if proxy_paths != paths:
            row["issues"].append(
                f"визуализация: идентификаторы {proxy_paths} != {paths}"
            )
            row["all_match"] = False
        rows.append(row)
    rows.sort(key=lambda row: (row["kind"], row["part_id"]))
    return {
        "rows": rows,
        "total": len(rows),
        "matched": sum(1 for row in rows if row["all_match"]),
        "mismatched": sum(1 for row in rows if not row["all_match"]),
        "fully_matched": all(row["all_match"] for row in rows) if rows else False,
    }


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
    "part_crosswalk",
    "prepare_kitchen_tree",
    "run_tier",
    "sha256_json",
    "verify_snapshot",
    "write_snapshot",
]
