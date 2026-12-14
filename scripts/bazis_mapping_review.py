"""Read-only CAD price mapping review. Suggestions are never approved mappings."""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from pathlib import Path


def norm(value):
    return ' '.join(str(value or '').casefold().split())


def cad_code(value):
    parts = str(value or '').splitlines()
    return parts[-1].strip() if len(parts) > 1 else ''


def category_hint(source, kind):
    if kind == 'edge':
        return ('кром',)
    code = cad_code(source).casefold()
    label = norm(source)
    if code.startswith('ldsp/') or 'лдсп' in label:
        return ('лдсп',)
    if code.startswith('f/') or 'фасад' in label:
        return ('фасад',)
    if code.startswith('st/') or 'столешниц' in label:
        return ('столешниц',)
    if any(v in label for v in ('хдф', 'лдвп', 'hdf')):
        return ('хдф', 'лдвп', 'hdf')
    if 'мдф' in label:
        return ('мдф',)
    return ()


def read_catalog(database):
    path = Path(database).resolve(strict=True)
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        items = [dict(row) for row in db.execute('SELECT * FROM price_items WHERE is_active=1')]
        matches = [dict(row) for row in db.execute('SELECT * FROM price_matches')]
    return items, matches


def build_review(spec, items, matches):
    grouped = {}

    def add(kind, source, dimensions, ref, length=None, object_count=None):
        key = (kind, str(source or ''), json.dumps(dimensions, sort_keys=True, ensure_ascii=False))
        row = grouped.setdefault(key, {'kind': kind, 'source': source, 'cad_code': cad_code(source),
            'dimensions': dimensions, 'cad_records': 0, 'source_refs': [], 'measured_length_mm': 0,
            'unknown_length_records': 0, 'cad_object_count': 0})
        row['cad_records'] += 1
        row['source_refs'].append(ref)
        if kind == 'edge':
            if isinstance(length, (int, float)) and not isinstance(length, bool) and length > 0:
                row['measured_length_mm'] += length
            else:
                row['unknown_length_records'] += 1
        if isinstance(object_count, int) and not isinstance(object_count, bool):
            row['cad_object_count'] += object_count

    for pidx, product in enumerate(spec.get('products', [])):
        for idx, panel in enumerate(product.get('panels', [])):
            ref = f'{pidx}:{panel.get("source_path") or idx}'
            add('panel', panel.get('material'), {'thickness_mm': panel.get('thickness_mm')}, ref)
            for eidx, edge in enumerate(panel.get('edges') or []):
                add('edge', edge.get('name'), {'width_mm': edge.get('width_mm'),
                    'thickness_mm': edge.get('thickness_mm'), 'nominal_from_code': edge.get('nominal_from_code')},
                    f'{ref}:edge:{eidx}', edge.get('length_mm'))
        for hidx, hardware in enumerate(product.get('extra_materials', [])):
            add('hardware', hardware.get('name'), {}, f'{pidx}:hardware:{hidx}', object_count=hardware.get('object_count'))

    by_id = {i['id']: i for i in items}
    mapped = defaultdict(list)
    for match in matches:
        if match.get('grade') == 'confirmed' and match.get('confirmed_by'):
            mapped[norm(match.get('source_name'))].append(match)
    for row in grouped.values():
        source = norm(row['source'])
        code = norm(row['cad_code'])
        hints = category_hint(row['source'], row['kind'])
        candidates = []
        existing = mapped[source]
        approved_ids = {m['price_item_id'] for m in existing}
        for item in items:
            names = {norm(item.get(k)) for k in ('name', 'sku', 'internal_id', 'manufacturer_sku', 'supplier_sku')}
            reasons = []
            if item['id'] in approved_ids:
                reasons.append('existing_confirmed_mapping')
            if source and source in names:
                reasons.append('exact_source_identity')
            if code and code in names:
                reasons.append('exact_CAD_code_candidate')
            if hints and any(h in norm(item.get('category')) for h in hints):
                reasons.append('category_candidate')
            if not reasons:
                continue
            dims = row['dimensions']
            expected_t = dims.get('thickness_mm')
            if expected_t is None:
                expected_t = (dims.get('nominal_from_code') or {}).get('thickness_mm')
            actual_t = item.get('thickness_mm')
            flags = []
            if expected_t is not None and actual_t is not None and actual_t != expected_t:
                if reasons == ['category_candidate']:
                    continue
                flags.append('thickness_mismatch')
            if expected_t is not None and actual_t is None:
                flags.append('price_thickness_unknown')
            if item.get('unit_price') is None or item.get('requires_manual_price'):
                flags.append('price_unavailable_or_manual')
            if item.get('confirmation_status') in ('unconfirmed', 'rejected'):
                flags.append('price_unconfirmed')
            candidates.append({**{k: item.get(k) for k in ('id', 'sku', 'internal_id', 'manufacturer_sku',
                'supplier_sku', 'name', 'category', 'brand', 'price_unit', 'unit_price', 'price_date',
                'price_source', 'thickness_mm', 'sheet_width_mm', 'sheet_height_mm', 'metadata_json')},
                'reasons': reasons, 'flags': flags})
        candidates.sort(key=lambda c: (c['reasons'] == ['category_candidate'], c['id']))
        row['existing_confirmed_mapping_ids'] = sorted(approved_ids)
        row['inactive_or_missing_mapping_ids'] = sorted(approved_ids - by_id.keys())
        row['candidates'] = candidates
        row['status'] = 'review_required' if candidates else 'no_catalog_candidate'
        row['purchase_quantity_verified'] = False
    return {'diagnostic_only': True, 'writes_catalog': False, 'groups': list(grouped.values()),
        'cad_record_count': sum(r['cad_records'] for r in grouped.values()), 'group_count': len(grouped)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', required=True, type=Path)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text(encoding='utf-8-sig'))
    report = build_review(spec, *read_catalog(args.database))
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)
    print(f'{report["cad_record_count"]} CAD records -> {report["group_count"]} review groups')


if __name__ == '__main__':
    main()
