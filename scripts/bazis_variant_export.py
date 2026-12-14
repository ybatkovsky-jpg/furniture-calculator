"""Экспорт трёх вариантных CAD-конструкций, снимков и геометрии Blender.

Единый путь: компоновка → один подбор материалов → вариантная конструкция →
снимок → смета из снимка → проверка артикулов CAD/закупка/визуализация.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_order_pipeline import (  # noqa: E402
    ensure_snapshot,
    prepare_kitchen_tree,
    run_tier,
)
from app.services.pricing_policy import load_policy_from_sqlite  # noqa: E402
from app.services.variant_catalog import load_catalog  # noqa: E402


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    catalog = load_catalog(args.db)
    policy = load_policy_from_sqlite(args.db)
    # Компоновка применяется ровно один раз и до построения вариантов.
    tree = prepare_kitchen_tree(
        json.loads(args.tree.read_text(encoding="utf-8"))
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for tier in ("base", "standard", "comfort"):
        snapshot, estimate, crosswalk = run_tier(
            tree, tier, catalog=catalog, policy=policy,
            job_id="stage4-test-kitchen",
        )
        ensure_snapshot(snapshot, args.out_dir / "snapshots")
        variant_tree = snapshot["construction"]["tree"]
        metadata = snapshot["construction"]["metadata"]
        geometry = snapshot["visualization"]["geometry"]
        (args.out_dir / f"variant_{tier}_tree.json").write_text(
            json.dumps(variant_tree, ensure_ascii=False), encoding="utf-8"
        )
        (args.out_dir / f"variant_{tier}_construction.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (args.out_dir / f"variant_{tier}_geometry.json").write_text(
            json.dumps(geometry, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (args.out_dir / f"variant_{tier}_estimate.json").write_text(
            json.dumps(estimate, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        (args.out_dir / f"variant_{tier}_articles.json").write_text(
            json.dumps(crosswalk, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        summary.append({
            "tier": tier,
            "snapshot_id": snapshot["snapshot_id"],
            "facade": metadata["facade"],
            "hinges": {k: metadata["hinges"][k] for k in (
                "article", "quantity", "source_hinge_leaves")},
            "handles": metadata["handles"],
            "edges": metadata["edges"],
            "drawer_systems": metadata["drawer_systems"],
            "facade_gaps": metadata["facade_gaps"],
            "issues": metadata["issues"],
            "panels": len(geometry["panels"]),
            "bounds_validation_errors": len(
                geometry["summary"].get("bounds_validation_messages") or []
            ),
            "articles_fully_matched": crosswalk["fully_matched"],
            "purchase_known": estimate["financial"]["purchase_known"],
            "client_price_status": estimate["client_price"]["status"],
        })
    (args.out_dir / "variants_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
