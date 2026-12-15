"""Реестр заказов и версий их расчётных снимков.

Реестр не привязан к REAL-KITCHEN-02: заказы и снимки обнаруживаются по
манифестам ``ORDER_CONFIGURATIONS_*.json`` и содержимому самих снимков.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services.bazis_working_library import LIBRARY_DIR

REGISTRY_PATH = LIBRARY_DIR / "orders" / "registry.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def discover_snapshots(library_dir: Path | None = None) -> list[dict[str, Any]]:
    library_dir = library_dir or LIBRARY_DIR
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    configuration_files = sorted(library_dir.glob("ORDER_CONFIGURATIONS_*.json"))
    for configuration_file in configuration_files:
        manifest = _load(configuration_file)
        for kind, key in (
            ("confirmed", "configurations"),
            ("alternative", "alternative_configurations"),
        ):
            for item in manifest.get(key) or []:
                snapshot_file = item.get("snapshot_file")
                if not snapshot_file:
                    continue
                snapshot_path = library_dir / str(snapshot_file)
                if not snapshot_path.is_file():
                    continue
                snapshot = _load(snapshot_path)
                order_id = str(
                    snapshot.get("project") or manifest.get("project") or ""
                ).strip()
                snapshot_id = str(
                    snapshot.get("snapshot_hash")
                    or item.get("snapshot_hash")
                    or ""
                ).strip()
                if not order_id or not snapshot_id:
                    continue
                key_pair = (order_id, snapshot_id)
                if key_pair in seen:
                    continue
                seen.add(key_pair)
                entries.append({
                    "order_id": order_id,
                    "order_version": int(
                        snapshot.get("published_version")
                        or item.get("published_version")
                        or 1
                    ),
                    "snapshot_id": snapshot_id,
                    "snapshot_short": snapshot_id[:12],
                    "snapshot_file": str(snapshot_file),
                    "tier": str(snapshot.get("tier") or item.get("tier") or ""),
                    "tier_name": str(
                        snapshot.get("name") or item.get("name") or ""
                    ),
                    "kind": kind,
                    "complete": bool(
                        (snapshot.get("configuration") or {}).get("complete")
                    ),
                    "visualization_file": (
                        (snapshot.get("visualization") or {}).get("file")
                        or item.get("visualization_file")
                    ),
                    "source_manifest": configuration_file.name,
                })
    entries.sort(key=lambda item: (
        item["order_id"], item["tier"], item["snapshot_short"]
    ))
    return entries


def build_registry(library_dir: Path | None = None) -> dict[str, Any]:
    snapshots = discover_snapshots(library_dir)
    orders: dict[str, dict[str, Any]] = {}
    for entry in snapshots:
        order = orders.setdefault(entry["order_id"], {
            "order_id": entry["order_id"],
            "versions": [],
            "snapshots": [],
        })
        if entry["order_version"] not in order["versions"]:
            order["versions"].append(entry["order_version"])
        order["snapshots"].append(entry)
    for order in orders.values():
        order["versions"].sort(reverse=True)
        order["latest_version"] = order["versions"][0] if order["versions"] else None
    return {
        "schema_version": 1,
        "orders": orders,
        "snapshots": snapshots,
        "note": (
            "Снимки обнаружены по ORDER_CONFIGURATIONS_*.json; каждый "
            "снимок привязан к order_id и snapshot_id."
        ),
    }


def write_registry(path: Path | None = None) -> dict[str, Any]:
    target = path or REGISTRY_PATH
    registry = build_registry()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return registry


def load_registry(path: Path | None = None) -> dict[str, Any]:
    target = path or REGISTRY_PATH
    if not target.is_file():
        return build_registry()
    return _load(target)


def resolve_snapshot(
    registry: dict[str, Any],
    *,
    order_id: str | None = None,
    snapshot_id: str | None = None,
    tier: str | None = None,
) -> dict[str, Any]:
    snapshots = list(registry.get("snapshots") or [])
    if order_id:
        snapshots = [
            item for item in snapshots if item.get("order_id") == order_id
        ]
    if snapshot_id:
        snapshots = [
            item for item in snapshots
            if item.get("snapshot_id") == snapshot_id
            or item.get("snapshot_short") == snapshot_id
            or str(item.get("snapshot_id") or "").startswith(snapshot_id)
        ]
    if tier:
        snapshots = [
            item for item in snapshots if item.get("tier") == tier
        ]
    if not snapshots:
        raise KeyError("снимок заказа не найден")
    snapshots.sort(
        key=lambda item: (
            -int(item.get("order_version") or 0),
            item.get("tier") or "",
            item.get("snapshot_short") or "",
        )
    )
    return snapshots[0]


def snapshot_path(entry: dict[str, Any], library_dir: Path | None = None) -> Path:
    library_dir = library_dir or LIBRARY_DIR
    return library_dir / str(entry["snapshot_file"])


def find_geometry_manifest(
    order_id: str, version: int | None = None
) -> tuple[Path, dict[str, Any]] | None:
    """Найти манифест фактической сборки B3D для заказа и версии."""
    for path in sorted(LIBRARY_DIR.rglob("*ASSEMBLY*.json")):
        try:
            data = _load(path)
        except (ValueError, OSError):
            continue
        if str(data.get("project") or "") != order_id:
            continue
        if version is not None and int(data.get("version") or 0) != version:
            continue
        return path, data
    return None
