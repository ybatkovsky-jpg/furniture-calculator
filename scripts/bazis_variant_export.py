"""Экспорт трёх вариантных CAD-конструкций и геометрии для Blender."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_blender_geometry import (
    build_blender_geometry,
    validate_geometry_against_tree,
)
from app.services.bazis_kitchen_layout import apply_kitchen_layout
from app.services.bazis_variant_construction import export_variant
from app.services.variant_catalog import load_catalog


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    catalog = load_catalog(args.db)
    tree = apply_kitchen_layout(json.loads(args.tree.read_text(encoding="utf-8")))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for tier in ("base", "standard", "comfort"):
        metadata = export_variant(tree, tier, args.out_dir, catalog=catalog)
        variant_tree = json.loads(
            (args.out_dir / f"variant_{tier}_tree.json").read_text(encoding="utf-8")
        )
        geometry = build_blender_geometry(variant_tree)
        errors = validate_geometry_against_tree(geometry, variant_tree)
        geometry["summary"]["bounds_validation_errors"] = len(errors)
        (args.out_dir / f"variant_{tier}_geometry.json").write_text(
            json.dumps(geometry, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        summary.append({
            "tier": tier,
            "facade": metadata["facade"],
            "hinges": {k: metadata["hinges"][k] for k in (
                "article", "quantity", "source_hinge_leaves")},
            "handles": metadata["handles"],
            "edges": metadata["edges"],
            "drawer_systems": metadata["drawer_systems"],
            "facade_gaps": metadata["facade_gaps"],
            "issues": metadata["issues"],
            "panels": len(geometry["panels"]),
            "bounds_validation_errors": len(errors),
        })
    (args.out_dir / "variants_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
