"""Экспорт дерева БАЗИС в промежуточный JSON для Blender.

Пример:
    python scripts/bazis_blender_export.py --tree temp/kitchen/tree_geometry.json \
        --out temp/kitchen/blender_geometry.json

В JSON попадают реальные контуры панелей, толщина, мировые координаты,
ориентация и материалы. Заводские системы ящиков и профили перечисляются
отдельно и сетками панелей не становятся.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.bazis_blender_geometry import build_blender_geometry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--tiers", type=Path,
                        help="tiers.json: перенести в JSON материалы и артикулы прайса")
    parser.add_argument("--tier", default=None,
                        help="ключ комплектации (base/standard/comfort); по умолчанию первая")
    parser.add_argument("--layout", choices=("kitchen",), default=None,
                        help="применить корректную компоновку кухни")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    tree = json.loads(args.tree.read_text(encoding="utf-8"))
    prices_meta = None
    if args.tiers is not None:
        rows = json.loads(args.tiers.read_text(encoding="utf-8"))
        row = (
            next((item for item in rows if item.get("tier") == args.tier), None)
            if args.tier else (rows[0] if rows else None)
        )
        prices_meta = {"assignments": row.get("assignments") or []} if row else None
    payload = build_blender_geometry(tree, prices_meta=prices_meta, layout=args.layout)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
