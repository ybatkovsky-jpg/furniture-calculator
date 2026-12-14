"""Read-only CAD-to-price adapter. Never computes a client price or approves a BOM."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from types import SimpleNamespace


def _decimal(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() and d > 0 else None


def _norm(value):
    return ' '.join(str(value or '').casefold().split())


def _unit(value):
    return {'м2': 'м²', 'м.п.': 'м', 'пог.м': 'м', 'шт.': 'шт'}.get(_norm(value), _norm(value))


def _amount(value):
    return str(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


async def load_catalog():
    """Use the application's configured ORM and existing confirmed mappings."""
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.models.price import PriceItem, PriceMatch

    fields = ('id', 'internal_id', 'sku', 'manufacturer_sku', 'supplier_sku',
              'name', 'category', 'brand', 'unit_price', 'price_unit',
              'purchase_unit', 'calculation_unit', 'unit_conversion',
              'thickness_mm', 'sheet_width_mm', 'sheet_height_mm', 'grain_direction',
              'metadata_json', 'price_source', 'price_date', 'updated_at',
              'confirmation_status', 'is_active', 'requires_manual_price')
    async with AsyncSessionLocal() as session:
        # One joined statement: the selected price revision and mapping belong
        # to the same database read, even when the catalog is being updated.
        rows = (await session.execute(select(PriceItem, PriceMatch).outerjoin(
            PriceMatch, PriceMatch.price_item_id == PriceItem.id
        ).order_by(PriceItem.id, PriceMatch.id))).all()
        items, matches = {}, []
        for item, match in rows:
            items[item.id] = {key: getattr(item, key) for key in fields}
            if match is not None:
                matches.append({key: getattr(match, key) for key in (
                    'source_name', 'source_category', 'source_unit', 'price_item_id',
                    'grade', 'confirmed_by', 'confirmed_at')})
    return list(items.values()), matches


def _price_ref(source, units, items, matches):
    """Exact identity or an existing confirmed mapping; no fuzzy first hit."""
    label = _norm(source)
    if not label:
        return None, 'material_identity_missing'
    explicit = [m for m in matches if _norm(m.get('source_name')) == label
                and m.get('grade') == 'confirmed' and m.get('confirmed_by')]
    if explicit:
        ids = {m['price_item_id'] for m in explicit if _unit(m.get('source_unit')) in units}
        if len(ids) != 1:
            return None, 'ambiguous_or_incompatible_mapping'
        candidates = [i for i in items if i['id'] in ids]
    else:
        candidates = [i for i in items if any(label == _norm(i.get(key))
                      for key in ('name', 'sku', 'manufacturer_sku', 'supplier_sku', 'internal_id'))]
    # Ambiguity is checked BEFORE price availability: a disabled/zero-priced
    # alternative must not silently change the chosen material or vendor.
    if len(candidates) != 1:
        return None, 'ambiguous_price_item' if candidates else 'no_exact_price_match'
    item = candidates[0]
    unit = _unit(item.get('price_unit'))
    if unit not in units:
        return None, 'incompatible_price_unit'
    if explicit and not any(m['price_item_id'] == item['id'] and _unit(m.get('source_unit')) == unit
                            for m in explicit):
        return None, 'unit_conversion_required'
    if (item.get('is_active') != 1 or item.get('requires_manual_price') != 0
            or item.get('confirmation_status') in ('unconfirmed', 'rejected')
            or _decimal(item.get('unit_price')) is None):
        return None, 'price_unavailable_or_unconfirmed'
    if any(item.get(key) and _unit(item[key]) != unit for key in ('purchase_unit', 'calculation_unit')):
        return None, 'unit_conversion_required'
    if item.get('unit_conversion') not in (None, 1, 1.0):
        return None, 'unit_conversion_required'
    return item, None


def build_procurement(spec, items, matches, *, nest=None):
    """Price only traceable quantities. Sheet packing delegates to existing domain.

    This is a partial procurement diagnostic, never a new financial engine.
    No confirmed hardware quantity is inferred from CAD component counts.
    """
    lines, missing = [], []
    groups = defaultdict(list)
    catalog_payload = {'items': sorted(items, key=lambda x: x['id']),
                       'matches': sorted(matches, key=lambda x: json.dumps(x, sort_keys=True, default=str))}
    version = hashlib.sha256(json.dumps(catalog_payload, sort_keys=True, default=str,
                                       ensure_ascii=False).encode()).hexdigest()

    def issue(source, code, refs):
        missing.append({'source': source, 'reason': code, 'source_refs': refs, 'amount_rub': None})

    def line(item, source, quantity, refs, **extra):
        rate = _decimal(item['unit_price'])
        lines.append({'source': source, 'source_refs': refs, 'price_item_id': item['id'],
                      'sku': item.get('sku'), 'internal_id': item.get('internal_id'),
                      'manufacturer_sku': item.get('manufacturer_sku'), 'supplier_sku': item.get('supplier_sku'),
                      'price_name': item['name'], 'price_category': item.get('category'),
                      'brand': item.get('brand'), 'confirmation_status': item.get('confirmation_status'),
                      'unit': _unit(item['price_unit']),
                      'quantity': str(quantity), 'unit_price_rub': str(rate),
                      'amount_rub': _amount(quantity * rate), 'price_source': item.get('price_source'),
                      'price_date': str(item['price_date']) if item.get('price_date') else None,
                      'price_updated_at': str(item['updated_at']) if item.get('updated_at') else None,
                      **extra})

    for product in spec.products:
        for panel in product.get('panels', []):
            source = panel.get('material')
            ref = str(panel.get('source_path') or panel.get('source_index'))
            w, h, t, q = (_decimal(panel.get(k)) for k in ('length_mm', 'width_mm', 'thickness_mm', 'quantity'))
            item, error = _price_ref(source, {'лист', 'м²'}, items, matches)
            if error:
                issue(source, error, [ref])
            elif (None in (w, h, t, q) or q != q.to_integral_value()
                  or _decimal(item.get('thickness_mm')) != t):
                issue(source, 'panel_geometry_or_thickness_unverified', [ref])
            elif _unit(item['price_unit']) == 'м²':
                line(item, source, w * h * q / Decimal(1_000_000), [ref],
                     quantity_basis='rectangular_blank_area')
            else:
                # Explicitly texture-free stock only: the current CAD export
                # does not yet establish its contour-axis/grain convention.
                sw, sh = (_decimal(item.get(k)) for k in ('sheet_width_mm', 'sheet_height_mm'))
                if (sw is None or sh is None or any(v != v.to_integral_value() for v in (sw, sh))):
                    issue(source, 'sheet_format_missing', [ref])
                elif _norm(item.get('grain_direction')) not in ('нет', 'none', 'без текстуры'):
                    issue(source, 'grain_convention_unverified', [ref])
                else:
                    groups[(item['id'], source, t)].append((item, ref, w, h, int(q)))
            edges = panel.get('edges')
            if edges is None:
                issue(panel.get('name'), 'edge_list_unverified', [ref])
            for edge in edges or []:
                source_e = edge.get('name')
                e_ref = f'{ref}:edge:{edge.get("side")}'
                length, width, thickness = (_decimal(edge.get(k)) for k in ('length_mm', 'width_mm', 'thickness_mm'))
                item_e, error_e = _price_ref(source_e, {'м'}, items, matches)
                if error_e:
                    issue(source_e, error_e, [e_ref])
                    continue
                meta = item_e.get('metadata_json') or {}
                stock_width = _decimal(meta.get('width_mm')) if isinstance(meta, dict) else None
                if (_norm(item_e.get('category')) != 'кромка' or None in (length, width, thickness, q)
                        or q != q.to_integral_value() or stock_width != width
                        or _decimal(item_e.get('thickness_mm')) != thickness):
                    issue(source_e, 'edge_dimensions_unverified', [e_ref])
                else:
                    line(item_e, source_e, length * q / Decimal(1000), [e_ref],
                         quantity_basis='measured_contour_length')
        for hardware in product.get('extra_materials', []):
            source = hardware.get('name')
            q = _decimal(hardware.get('quantity'))
            unit = _unit(hardware.get('unit'))
            if hardware.get('purchase_verified') is not True or q is None or unit not in ('шт', 'комплект'):
                issue(source, 'hardware_purchase_quantity_unverified', [])
                continue
            item, error = _price_ref(source, {unit}, items, matches)
            if error:
                issue(source, error, [])
            elif q != q.to_integral_value():
                issue(source, 'hardware_purchase_quantity_unverified', [])
            else:
                line(item, source, q, [], quantity_basis='verified_purchase_quantity')
        for row in product.get('object_inventory', []):
            if row['classification'] in ('profile_candidate', 'drawer_component_candidate', 'unresolved_geometry', 'invalid'):
                raw = row['source'] if isinstance(row['source'], dict) else {}
                issue(raw.get('name'), row['classification'], [str(row['index'])])

    for (item_id, source, thickness), rows in groups.items():
        item = rows[0][0]
        refs = [row[1] for row in rows]
        if nest is None:
            from app.domain.nesting import nest_parts_guillotine
            nest = nest_parts_guillotine
        # Use full identity (SKU and source decor), not the coarse material group.
        key = f'bazis:{item_id}:{source}:{thickness}'
        parts = [SimpleNamespace(material=key, name=f'{ref}:{i}', width_mm=int(w.to_integral_value(rounding=ROUND_CEILING)),
                                  height_mm=int(h.to_integral_value(rounding=ROUND_CEILING)), quantity=q,
                                  grain_direction=None)
                 for i, (_, ref, w, h, q) in enumerate(rows)]
        result = nest(parts, sheet_sizes={key: (int(item['sheet_width_mm']), int(item['sheet_height_mm']))})
        placed = sum(len(layout.parts) for layout in result.layouts)
        if result.unplaced or placed != sum(p.quantity for p in parts) or result.sheets_count <= 0:
            issue(source, 'sheet_nesting_incomplete', refs)
        else:
            line(item, source, Decimal(result.sheets_count), refs, quantity_basis='geometric_sheet_nesting',
                 sheet_format_mm=[item['sheet_width_mm'], item['sheet_height_mm']])

    return {'price_version': version, 'lines': lines, 'missing': missing,
            'known_purchase_cost_rub': _amount(sum((Decimal(row['amount_rub']) for row in lines), Decimal(0))) if lines else None,
            'complete': False, 'can_issue_kp': False,
            'note': 'Частичная закупочная оценка; не полная себестоимость и не цена клиенту.'}
