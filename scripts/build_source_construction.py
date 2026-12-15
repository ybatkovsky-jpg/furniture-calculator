"""Сохранить исходную конструкцию из details.txt в машинном виде."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.source_construction import (
    load_elements_report,
    load_materials_report,
    load_source_panels,
    source_panel_summary,
    source_panel_tree,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--details", required=True)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--materials")
    parser.add_argument("--elements")
    args = parser.parse_args()
    rows = load_source_panels(args.details)
    if not rows:
        print("details: подходящих панелей не найдено")
        return 1
    tree = source_panel_tree(rows, project_name=args.project_id)
    payload = {
        "project_id": args.project_id,
        "source": "PRO100 details.txt",
        "summary": source_panel_summary(rows),
        "panels": rows,
        "tree_panel_count": len(tree["panels"]),
        "materials_report": (
            load_materials_report(args.materials) if args.materials else []
        ),
        "elements_report": (
            load_elements_report(args.elements) if args.elements else []
        ),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(
        args.project_id,
        "panels", len(rows),
        "area", payload["summary"]["area_m2"],
        "tree", payload["tree_panel_count"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
