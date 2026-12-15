"""Read-only CAD-to-price adapter. Never computes a client price or approves a BOM."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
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


# Пять классов неподтверждённых позиций (требование интеграции):
# 1) missing_price — цены действительно нет в действующем прайсе;
# 2) price_not_mapped — цена есть, но позиция CAD не сопоставлена;
# 3) quantity_unverified — цена есть, количество не подтверждено;
# 4) material_incompatible — цена есть, характеристики не совпадают;
# 5) technology_operation — технологическая операция/данные не выгружены.
_MISSING_CATEGORY = {
    'no_exact_price_match': 'missing_price',
    'frozen_variant_item_missing': 'price_not_mapped',
    'price_exists_unmapped': 'price_not_mapped',
    'ambiguous_price_item': 'price_not_mapped',
    'unit_conversion_required': 'price_not_mapped',
    'incompatible_price_unit': 'material_incompatible',
    'ambiguous_or_incompatible_mapping': 'material_incompatible',
    'material_identity_missing': 'technology_operation',
    'price_unavailable_or_unconfirmed': 'missing_price',
    'panel_geometry_or_thickness_unverified': 'material_incompatible',
    'panel_material_rule_unverified': 'material_incompatible',
    'no_compatible_tier_material': 'material_incompatible',
    'edge_dimensions_unverified': 'material_incompatible',
    'edge_list_unverified': 'technology_operation',
    'sheet_format_missing': 'technology_operation',
    'grain_convention_unverified': 'technology_operation',
    'sheet_nesting_incomplete': 'technology_operation',
    'hardware_purchase_quantity_unverified': 'quantity_unverified',
    'drawer_system_width_unverified': 'price_not_mapped',
    'drawer_system_geometry_unverified': 'quantity_unverified',
    'drawer_system_not_in_catalog': 'missing_price',
    'profile_candidate': 'technology_operation',
    'unresolved_geometry': 'technology_operation',
    'invalid': 'technology_operation',
}


def missing_category(reason: str) -> str:
    """Класс неподтверждённой позиции по коду причины."""
    return _MISSING_CATEGORY.get(str(reason or ''), 'missing_price')


def _edge_width(item) -> Decimal | None:
    """Ширина кромки из позиции прайса: явное поле, metadata или код артикула."""
    explicit = _decimal(item.get('edge_width_mm'))
    if explicit is not None:
        return explicit
    meta = item.get('metadata_json') or {}
    if isinstance(meta, dict):
        width = _decimal(meta.get('width_mm'))
        if width is not None:
            return width
    import re
    match = re.search(r'K\d{2}x(\d+)', str(item.get('name') or ''), re.IGNORECASE)
    return Decimal(match.group(1)) if match else None


def _similar_price_exists(label: str, items) -> bool:
    """Есть ли в прайсе позиция с тем же назначением, но другим названием.

    Проверка нужна только для классификации: «цены нет» и «цена есть, но
    сопоставления нет» — разные категории. Цена по этой проверке не берётся.
    """
    tokens = [token for token in label.replace('\\', ' ').replace('/', ' ').split()
              if len(token) >= 5]
    if not tokens:
        return False
    for item in items:
        text = _norm(item.get('name'))
        if any(token in text for token in tokens):
            return True
    return False


def _is_alternative(item, matches) -> bool:
    """Цена получена из альтернативного реестра, а не из прайса.

    Альтернативные позиции нужны для диагностического закрытия пробелов,
    но не могут попадать в подтверждённую закупку. Признак берётся из
    метаданных позиции/сопоставления, а не из названия или цены.
    """
    meta = item.get('metadata_json') or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = {}
    if isinstance(meta, dict) and meta.get('alternative') is True:
        return True
    if str(item.get('confirmation_status') or '') == 'alternative':
        return True
    if str(item.get('article') or '').startswith('ALT-'):
        return True
    for match in matches or []:
        try:
            same_item = int(match.get('price_item_id')) == int(item.get('id'))
        except (TypeError, ValueError):
            same_item = False
        if not same_item:
            continue
        if str(match.get('spec_basis') or '') == 'alternative_material':
            return True
        if str(match.get('confirmed_by') or '').startswith(
            'alternative_evidence:'
        ):
            return True
        if str(match.get('match_kind') or '') == 'alternative':
            return True
    return False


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


def _price_ref(source, units, items, matches, preferred_id=None):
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
    if len(candidates) != 1 and preferred_id is not None:
        preferred = [
            item for item in candidates
            if item.get('id') == preferred_id
        ]
        if len(preferred) == 1:
            candidates = preferred
    if len(candidates) != 1:
        if candidates:
            return None, 'ambiguous_price_item'
        return None, 'no_exact_price_match'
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


def _drawer_width(item) -> Decimal | None:
    """Номинальная ширина готовой системы ящиков из позиции прайса.

    Ширина не выводится из цены и не подставляется «ближайшая»: если её нет
    ни в явном поле, ни в metadata, ни в артикуле — сопоставление не
    подтверждено.
    """
    for key in ('nominal_width_mm', 'drawer_width_mm', 'width_mm'):
        value = _decimal(item.get(key))
        if value is not None:
            return value
    meta = item.get('metadata_json') or {}
    if isinstance(meta, dict):
        for key in ('nominal_width_mm', 'drawer_width_mm', 'width_mm', 'length_mm'):
            value = _decimal(meta.get(key))
            if value is not None:
                return value
    import re
    # «101 мм» в названии ящика — это высота, а не ширина. Берём число из
    # названия только при явной подписи ширины.
    match = re.search(
        r'(?:ширин\w*|width)\s*[:=]?\s*(\d{3})',
        str(item.get('name') or ''), re.IGNORECASE,
    )
    return Decimal(match.group(1)) if match else None


def _candidate_outer_dims(item) -> tuple[Decimal, Decimal, Decimal] | None:
    """Фактические наружные размеры готовой системы из метаданных/полей.

    Номинальная ширина серии (`nominal_width_mm`/«х500») для монтажной
    проверки не подходит: это не габарит короба.
    """
    meta = item.get("metadata_json") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = {}
    if not isinstance(meta, dict):
        meta = {}
    dims = []
    for axis in ("width", "height", "depth"):
        value = None
        for key in (
            f"outer_{axis}_mm", f"installation_{axis}_mm",
            f"cabinet_inner_{axis}_mm",
        ):
            value = _decimal(item.get(key))
            if value is not None:
                break
            value = _decimal(meta.get(key))
            if value is not None:
                break
        if value is None:
            return None
        dims.append(value)
    return dims[0], dims[1], dims[2]


def select_drawer_system(
    system,
    candidates,
    preferred=None,
    *,
    require_installation_dims: bool | None = None,
):
    """Подобрать заводскую систему ящиков по номинальной ширине и высоте.

    Возвращает `(item, reason, candidates_preview)`. Готовый ящик нельзя
    растянуть как панель ЛДСП: при отсутствии подтверждённой ширины в прайсе
    система остаётся неподобранной, а не получает цену «похожего» размера.

    Если у CAD-системы есть фактические монтажные габариты
    (`installation_width_mm/height/depth`), подбор идёт только по наружным
    габаритам позиции прайса (`outer_*` или `installation_*` в metadata).
    Номинальная ширина серии в этом случае не используется.
    """
    candidates = [preferred] if preferred is not None else list(candidates)
    width = _decimal(system.get('nominal_width_mm'))
    height = _decimal(system.get('height_mm'))
    install = tuple(
        _decimal(system.get(key)) for key in (
            "installation_width_mm", "installation_height_mm",
            "installation_depth_mm",
        )
    )
    actual = (
        require_installation_dims
        if require_installation_dims is not None
        else any(value is not None for value in install)
    )
    if actual:
        if any(value is None for value in install):
            return None, 'drawer_system_geometry_unverified', []
        with_dims = [
            (item, dims) for item in candidates
            if (dims := _candidate_outer_dims(item)) is not None
        ]
        preview = [{
            'id': item.get('id'), 'name': item.get('name'),
            'unit_price': str(item.get('unit_price')),
            'outer_dims_mm': [str(value) for value in dims],
        } for item, dims in with_dims]
        if not with_dims:
            return None, 'drawer_system_geometry_unverified', preview
        tolerance = Decimal('1.0')
        fits = [
            item for item, dims in with_dims
            if all(dims[i] <= install[i] + tolerance for i in range(3))
        ]
        if len(fits) == 1:
            return fits[0], None, preview
        if len(fits) > 1:
            return None, 'ambiguous_price_item', preview
        return None, 'drawer_system_not_in_catalog', preview
    if width is None:
        return None, 'drawer_system_geometry_unverified', []
    preview = [{'id': item.get('id'), 'name': item.get('name'),
            'unit_price': str(item.get('unit_price')),
                'width_mm': str(_drawer_width(item)) if _drawer_width(item) else None,
                'outer_dims_mm': (
                    [str(value) for value in _candidate_outer_dims(item)]
                    if _candidate_outer_dims(item) is not None else None
                )}
               for item in candidates]
    exact = []
    width_known = False
    for item in candidates:
        item_width = _drawer_width(item)
        if item_width is None:
            continue
        width_known = True
        if abs(item_width - width) > Decimal('0.5'):
            continue
        if height is not None:
            item_height = _decimal(item.get('height_mm'))
            meta = item.get('metadata_json') or {}
            if item_height is None and isinstance(meta, dict):
                item_height = _decimal(meta.get('height_mm'))
            if item_height is not None and abs(item_height - height) > Decimal(12):
                continue
        exact.append(item)
    if len(exact) == 1:
        return exact[0], None, preview
    if len(exact) > 1:
        return None, 'ambiguous_price_item', preview
    if width_known:
        return None, 'drawer_system_not_in_catalog', preview
    return None, 'drawer_system_width_unverified', preview


def build_procurement(
    spec, items, matches, *, nest=None, drawer_candidates=None,
    verified_library=False,
):
    """Price only traceable quantities. Sheet packing delegates to existing domain.

    This is a partial procurement diagnostic, never a new financial engine.
    No confirmed hardware quantity is inferred from CAD component counts.
    """
    lines, missing, unverified, assumptions = [], [], [], []
    groups = defaultdict(list)
    catalog_payload = {'items': sorted(items, key=lambda x: x['id']),
                       'matches': sorted(matches, key=lambda x: json.dumps(x, sort_keys=True, default=str))}
    version = hashlib.sha256(json.dumps(catalog_payload, sort_keys=True, default=str,
                                       ensure_ascii=False).encode()).hexdigest()

    def issue(source, code, refs, **extra):
        category = extra.pop('category', missing_category(code))
        candidate_prices = None
        if code == 'no_exact_price_match' and _similar_price_exists(_norm(source), items):
            # Цена в прайсе есть, но позиция CAD не сопоставлена: это не
            # «цены нет», а отсутствие подтверждённого сопоставления.
            category = 'price_not_mapped'
            candidate_prices = [{'id': item.get('id'), 'name': item.get('name'),
                                 'unit_price': str(item.get('unit_price'))}
                                for item in items
                                if any(token in _norm(item.get('name'))
                                       for token in _norm(source).split() if len(token) >= 5)][:8]
        missing.append({'source': source, 'reason': code,
                        'category': category,
                        'source_refs': refs, 'amount_rub': None,
                        **({'candidate_prices': candidate_prices} if candidate_prices else {}),
                        **extra})

    def line(item, source, quantity, refs, **extra):
        rate = _decimal(item['unit_price'])
        alternative = _is_alternative(item, matches)
        row = {'source': source, 'source_refs': refs, 'price_item_id': item['id'],
               'sku': item.get('sku'), 'internal_id': item.get('internal_id'),
               'manufacturer_sku': item.get('manufacturer_sku'), 'supplier_sku': item.get('supplier_sku'),
               'article': item.get('article') or item.get('sku')
               or item.get('internal_id') or f"ID-{item['id']}",
               'price_name': item['name'], 'price_category': item.get('category'),
               'brand': item.get('brand'), 'confirmation_status': item.get('confirmation_status'),
               'role': item.get('source_role'),
               'unit': _unit(item['price_unit']),
               'quantity': str(quantity), 'unit_price_rub': str(rate),
               'amount_rub': _amount(quantity * rate), 'price_source': item.get('price_source'),
               'price_date': str(item['price_date']) if item.get('price_date') else None,
               'price_updated_at': str(item['updated_at']) if item.get('updated_at') else None,
               'alternative_price': alternative,
               **extra}
        lines.append(row)
        return row

    for product in spec.products:
        for panel in product.get('panels', []):
            source = panel.get('material')
            ref = str(panel.get('source_path') or panel.get('source_index')
                      or panel.get('name') or '')
            w, h, t, q = (_decimal(panel.get(k)) for k in ('length_mm', 'width_mm', 'thickness_mm', 'quantity'))
            if not panel.get('price_unmapped'):
                item, error = _price_ref(
                    source, {'лист', 'м²'}, items, matches,
                    preferred_id=panel.get('price_item_id'),
                )
                item_thickness = _decimal(item.get('thickness_mm')) if item else None
                thickness_assumed = (
                    item is not None and item_thickness is None
                    and _unit(item['price_unit']) in ('лист', 'м²') and t is not None
                )
                matched_thickness_override = (
                    panel.get('material_source') == 'price_match'
                    and item_thickness is not None and t is not None
                    and item_thickness != t
                )
                if error:
                    issue(source, error, [ref])
                elif (None in (w, h, t, q) or q != q.to_integral_value()
                      or (item_thickness is not None and item_thickness != t
                          and not matched_thickness_override)):
                    issue(source, 'panel_geometry_or_thickness_unverified', [ref])
                elif thickness_assumed:
                    # У позиции прайса толщина не заполнена. Мы не переписываем
                    # характеристику позиции: фиксируем допущение отдельно.
                    assumption_row = {
                        'source': source, 'ref': ref, 'characteristic': 'thickness_mm',
                        'assumed_value': str(t),
                        'basis': 'толщина CAD-панели; в позиции прайса толщина не указана',
                        'price_item_id': item.get('id'),
                        'reason': 'thickness_assumed_mm',
                        'category': 'assumption',
                    }
                    if _unit(item['price_unit']) == 'м²':
                        assumptions.append(assumption_row)
                        line(item, source, w * h * q / Decimal(1_000_000), [ref],
                             quantity_basis='rectangular_blank_area',
                             characteristic_status='assumed',
                             thickness_assumed_mm=str(t))
                    else:
                        sw, sh = (_decimal(item.get(k)) for k in ('sheet_width_mm', 'sheet_height_mm'))
                        if (sw is None or sh is None or any(v != v.to_integral_value() for v in (sw, sh))):
                            issue(source, 'sheet_format_missing', [ref])
                        elif _norm(item.get('grain_direction')) not in (
                            'нет', 'none', 'без текстуры', 'вдоль', 'поперёк',
                            'поперек', 'вертикально', 'горизонтально',
                        ):
                            issue(source, 'grain_convention_unverified', [ref])
                        else:
                            assumptions.append(assumption_row)
                            groups[
                                (item['id'], t)
                            ].append((item, source, ref, w, h, int(q), t))
                elif _unit(item['price_unit']) == 'м²':
                    line(item, source, w * h * q / Decimal(1_000_000), [ref],
                         quantity_basis='rectangular_blank_area',
                         design_thickness_mm=(str(t) if matched_thickness_override else None),
                         price_thickness_mm=(str(item_thickness) if matched_thickness_override else None))
                else:
                    # Explicitly texture-free stock only: the current CAD export
                    # does not yet establish its contour-axis/grain convention.
                    sw, sh = (_decimal(item.get(k)) for k in ('sheet_width_mm', 'sheet_height_mm'))
                    if (sw is None or sh is None or any(v != v.to_integral_value() for v in (sw, sh))):
                        issue(source, 'sheet_format_missing', [ref])
                    elif _norm(item.get('grain_direction')) not in (
                        'нет', 'none', 'без текстуры', 'вдоль', 'поперёк',
                        'поперек', 'вертикально', 'горизонтально',
                    ):
                        issue(source, 'grain_convention_unverified', [ref])
                    else:
                            groups[
                                (item['id'], t)
                            ].append((item, source, ref, w, h, int(q), t))
            edges = panel.get('edges')
            if edges is None and not panel.get('price_unmapped'):
                issue(panel.get('name'), 'edge_list_unverified', [ref])
            for edge in edges or []:
                source_e = edge.get('name')
                e_ref = f'{ref}:edge:{edge.get("side")}'
                length, width, thickness = (_decimal(edge.get(k)) for k in ('length_mm', 'width_mm', 'thickness_mm'))
                item_e, error_e = _price_ref(
                    source_e, {'м'}, items, matches,
                    preferred_id=edge.get('price_item_id'),
                )
                if error_e:
                    issue(source_e, error_e, [e_ref])
                    continue
                stock_width = _edge_width(item_e)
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
            quantity_status = str(hardware.get('quantity_status') or '')
            unverified_quantity = (
                quantity_status == 'unverified'
                or hardware.get('quantity_verified') is False
            )
            if (hardware.get('purchase_verified') is not True and not unverified_quantity) \
                    or q is None or unit not in ('шт', 'комплект', 'м'):
                issue(source, 'hardware_purchase_quantity_unverified', [],
                      quantity=str(q) if q is not None else None, unit=unit or None,
                      quantity_basis=hardware.get('quantity_basis'))
                continue
            item, error = _price_ref(
                source, {unit}, items, matches,
                preferred_id=hardware.get('price_item_id'),
            )
            if error:
                issue(source, error, [])
            elif unit in ('шт', 'комплект') and q != q.to_integral_value():
                issue(source, 'hardware_purchase_quantity_unverified', [],
                      quantity=str(q), unit=unit)
            else:
                basis = ('structural_sets_unverified' if unverified_quantity
                         else 'verified_purchase_quantity')
                row = line(item, source, q, [], quantity_basis=basis,
                           quantity_status='unverified' if unverified_quantity else 'verified')
                if unverified_quantity:
                    unverified.append({
                        'source': source, 'category': 'quantity_unverified',
                        'reason': 'structural_sets_unverified',
                        'quantity': str(q), 'unit': unit,
                        'amount_rub': row['amount_rub'],
                        'price_item_id': item.get('id'),
                        'quantity_basis': hardware.get('quantity_basis') or basis,
                    })
        for row in product.get('object_inventory', []):
            classification = row.get('classification')
            raw = row['source'] if isinstance(row['source'], dict) else {}
            name = raw.get('name')
            if classification == 'drawer_system_candidate':
                system_input = {
                    **raw,
                    'nominal_width_mm': (
                        row.get('nominal_width_mm')
                        if row.get('nominal_width_mm') is not None
                        else raw.get('nominal_width_mm')
                    ),
                    'height_mm': (
                        row.get('height_mm')
                        if row.get('height_mm') is not None
                        else raw.get('height_mm')
                    ),
                    **{
                        key: row.get(key)
                        for key in (
                            'installation_width_mm', 'installation_height_mm',
                            'installation_depth_mm',
                        )
                        if row.get(key) is not None
                    },
                }
                item, reason, candidates = select_drawer_system(
                    system_input, list(drawer_candidates or [])
                )
                if item is not None:
                    line(item, name, Decimal(1), [str(row.get('index'))],
                         quantity_basis='factory_drawer_system_selected_by_width',
                         quantity_status='unverified',
                         nominal_width_mm=raw.get('nominal_width_mm'),
                         drawer_height_mm=raw.get('height_mm'))
                    unverified.append({
                        'source': name, 'category': 'quantity_unverified',
                        'reason': 'factory_drawer_system_count',
                        'quantity': '1', 'unit': 'шт',
                        'amount_rub': _amount(_decimal(item['unit_price'])),
                        'price_item_id': item.get('id'),
                        'nominal_width_mm': raw.get('nominal_width_mm'),
                        'drawer_height_mm': raw.get('height_mm'),
                    })
                else:
                    issue(name, reason or 'drawer_system_not_in_catalog',
                          [str(row.get('index'))],
                          nominal_width_mm=raw.get('nominal_width_mm'),
                          drawer_height_mm=raw.get('height_mm'),
                          candidate_prices=candidates)
            elif classification in ('profile_candidate', 'unresolved_geometry', 'invalid'):
                issue(name, classification, [str(row.get('index'))])
            elif classification in ('drawer_system_component', 'drawer_component_candidate',
                                     'facade_assembly_candidate'):
                # Компоненты готовой системы/фасадной сборки не являются
                # самостоятельной закупочной позицией: их учитывает родитель
                # или фасадная панель.
                continue

    nesting_rows = []
    for (item_id, design_thickness), rows in groups.items():
        item = rows[0][0]
        source = rows[0][1]
        refs = [row[2] for row in rows]
        if nest is None:
            from app.domain.nesting import nest_parts_guillotine
            nest = nest_parts_guillotine
        # Один артикул и одна конструктивная толщина — один раскрой.
        # Разные толщины CAD не объединяем даже при одном коммерческом
        # артикуле: иначе лист 18 мм «поглощает» деталь 19 мм без
        # перестройки конструкции.
        key = f'bazis:{item_id}:{design_thickness}'
        grain = _norm(item.get('grain_direction'))
        grain_direction = (
            None if grain in ('нет', 'none', 'без текстуры') else grain
        )
        parts = [SimpleNamespace(material=key, name=f'{ref}:{i}', width_mm=int(w.to_integral_value(rounding=ROUND_CEILING)),
                                  height_mm=int(h.to_integral_value(rounding=ROUND_CEILING)), quantity=q,
                                  grain_direction=grain_direction)
                 for i, (_, _source, ref, w, h, q, _t) in enumerate(rows)]
        sheet = (int(item['sheet_width_mm']), int(item['sheet_height_mm']))
        if grain_direction is not None:
            # Направление рисунка задано относительно CAD-контура. Раскрой
            # строим в осях, где ось рисунка — длинная сторона листа; физический
            # лист при этом просто развёрнут на 90°, цена и площадь не меняются.
            sheet = (sheet[1], sheet[0])
            assumptions.append({
                'source': source, 'ref': refs[0],
                'characteristic': 'grain_axis', 'assumed_value': grain_direction,
                'basis': 'ось рисунка CAD принята вдоль длинной стороны листа; '
                         'лист в раскрое развёрнут на 90°',
                'price_item_id': item.get('id'),
                'reason': 'grain_axis_from_cad_contour',
                'category': 'assumption',
            })
        result = nest(parts, sheet_sizes={key: sheet})
        placed = sum(len(layout.parts) for layout in result.layouts)
        if result.unplaced or placed != sum(p.quantity for p in parts) or result.sheets_count <= 0:
            issue(source, 'sheet_nesting_incomplete', refs)
        else:
            nesting_rows.append({
                'key': key,
                'source': source,
                'price_item_id': item_id,
                'sheets': int(result.sheets_count),
                'sheet_format_mm': [
                    item['sheet_width_mm'], item['sheet_height_mm'],
                ],
                'waste_percent': getattr(result, 'waste_percent', None),
                'layouts': [
                    {
                        'sheet_index': getattr(layout, 'sheet_index', index),
                        'width_mm': getattr(layout, 'width_mm', None),
                        'height_mm': getattr(layout, 'height_mm', None),
                        'parts': [
                            {
                                'name': getattr(part, 'name', None),
                                'x_mm': getattr(part, 'x_mm', None),
                                'y_mm': getattr(part, 'y_mm', None),
                                'width_mm': getattr(part, 'width_mm', None),
                                'height_mm': getattr(part, 'height_mm', None),
                                'rotated': getattr(part, 'rotated', None),
                            }
                            for part in layout.parts
                        ],
                    }
                    for index, layout in enumerate(result.layouts)
                ],
            })
            line(
                item, source, Decimal(result.sheets_count), refs,
                quantity_basis='geometric_sheet_nesting',
                sheet_format_mm=[
                    item['sheet_width_mm'], item['sheet_height_mm'],
                ],
                nesting_key=key,
                characteristic_status=(
                    'assumed'
                    if _decimal(item.get('thickness_mm')) is None
                    else 'verified'
                ),
                thickness_assumed_mm=(
                    str(rows[0][6])
                    if _decimal(item.get('thickness_mm')) is None
                    else None
                ),
            )

    for row in lines:
        if row.get('alternative_price'):
            row['cost_class'] = 'alternative'
        elif row.get('characteristic_status') == 'assumed':
            row['cost_class'] = 'assumed_characteristic'
        elif row.get('quantity_status') == 'unverified':
            row['cost_class'] = 'unverified_quantity'
        else:
            row['cost_class'] = 'confirmed'
    by_status = defaultdict(lambda: Decimal(0))
    for row in lines:
        by_status[row['cost_class']] += Decimal(row['amount_rub'])
    total = sum(by_status.values(), Decimal(0))
    alternative_lines = any(row.get('alternative_price') for row in lines)
    complete = (
        verified_library
        and bool(lines)
        and not missing
        and not unverified
        and not assumptions
        and not alternative_lines
    )
    return {
        'price_version': version, 'lines': lines, 'missing': missing,
        'unverified_quantities': unverified,
        'assumptions': assumptions,
        'joint_nesting_scope': 'order',
        'nesting': nesting_rows,
        'known_purchase_cost_rub': _amount(total) if lines else None,
        'confirmed_purchase_cost_rub': _amount(by_status['confirmed']),
        'assumed_characteristic_cost_rub': _amount(by_status['assumed_characteristic']),
        'unverified_quantity_cost_rub': _amount(by_status['unverified_quantity']),
        'alternative_purchase_cost_rub': _amount(by_status['alternative']),
        'cost_breakdown_by_status': {
            key: _amount(value) for key, value in by_status.items()
        },
        'complete': complete, 'can_issue_kp': complete,
        'note': 'Частичная закупочная оценка; не полная себестоимость и не цена клиенту.',
    }
