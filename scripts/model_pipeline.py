"""BAZ-03: CAD specification -> traceable partial procurement, no client price."""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_procurement import build_procurement, load_catalog  # noqa: E402
from app.services.bazis_tree_import import tree_to_spec  # noqa: E402

MODEL = Path(os.environ.get('MODEL_PATH', str(ROOT / 'temp' / 'confirmed_kitchen.json')))
OUT = Path(os.environ.get('MODEL_OUTPUT_DIR', r'C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02'))
JOB_ID = os.environ.get('MODEL_JOB_ID', '')
MODEL_FILE = os.environ.get('MODEL_FILE', 'confirmed_kitchen.b3d')


def main() -> int:
    data = json.loads(MODEL.read_text(encoding='utf-8-sig'))
    if not isinstance(data.get('panels'), list) or not data['panels']:
        raise ValueError('empty model: no panels')
    spec = tree_to_spec(data)
    OUT.mkdir(parents=True, exist_ok=True)
    fields = ('source_path', 'source_index', 'name', 'material', 'length_mm', 'width_mm',
              'thickness_mm', 'quantity', 'texture_orientation', 'purchase_verified')
    with (OUT / 'MODEL_SPEC.csv').open('w', encoding='utf-8-sig', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for product in spec.products:
            writer.writerows(product['panels'])
    # Database failures propagate as a nonzero process exit. Never substitute
    # yesterday's price list, a hardcoded price, or zero for missing data.
    items, matches = asyncio.run(load_catalog())
    result = build_procurement(spec, items, matches)
    payload = {'model': str(MODEL), 'model_file': MODEL_FILE, 'job_id': JOB_ID,
               'objects': len(data['panels']), 'specification_complete': spec.complete,
               'specification_warnings': spec.warnings, **result}
    (OUT / 'MODEL_COST.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
