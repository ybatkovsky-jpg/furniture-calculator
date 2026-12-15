"""BAZ-03: prices from catalog records, no silent fallback or final pricing."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.services.bazis_procurement import build_procurement, select_drawer_system
from app.services.bazis_spec import BazisSpec


def price(**changes):
    row = {'id': 1, 'name': 'Плита A', 'sku': 'A', 'category': 'ЛДСП',
           'unit_price': 1250.5, 'price_unit': 'м²', 'thickness_mm': 16,
           'is_active': 1, 'requires_manual_price': 0, 'confirmation_status': 'confirmed',
           'unit_conversion': 1, 'price_source': 'test price', 'price_date': '2026-12-01'}
    return {**row, **changes}


def panel(**changes):
    row = {'source_path': 'model.1', 'material': 'Плита A', 'length_mm': 1000,
           'width_mm': 500, 'thickness_mm': 16, 'quantity': 1, 'edges': []}
    return {**row, **changes}


def spec(panels=(), hardware=(), inventory=()):
    return BazisSpec({}, [{'panels': list(panels), 'extra_materials': list(hardware),
                           'object_inventory': list(inventory)}])


def test_catalog_price_changes_partial_cost_and_version():
    model = spec([panel()])
    a = build_procurement(model, [price()], [])
    b = build_procurement(model, [price(unit_price=1400)], [])
    assert a['known_purchase_cost_rub'] == '625.25'
    assert b['known_purchase_cost_rub'] == '700.00'
    assert a['price_version'] != b['price_version']
    assert a['lines'][0]['price_item_id'] == 1
    assert a['lines'][0]['sku'] == 'A'
    assert a['lines'][0]['price_date'] == '2026-12-01'
    assert not a['complete'] and not a['can_issue_kp']
    assert 'cost_default_30' not in a


@pytest.mark.parametrize(('changes', 'reason'), [
    ({'unit_price': None}, 'price_unavailable_or_unconfirmed'),
    ({'unit_price': 0}, 'price_unavailable_or_unconfirmed'),
    ({'unit_price': float('nan')}, 'price_unavailable_or_unconfirmed'),
    ({'is_active': 0}, 'price_unavailable_or_unconfirmed'),
    ({'requires_manual_price': 1}, 'price_unavailable_or_unconfirmed'),
    ({'confirmation_status': 'unconfirmed'}, 'price_unavailable_or_unconfirmed'),
    ({'price_unit': 'шт'}, 'incompatible_price_unit'),
    ({'purchase_unit': 'лист'}, 'unit_conversion_required'),
    ({'unit_conversion': 2}, 'unit_conversion_required'),
    ({'thickness_mm': 18}, 'panel_geometry_or_thickness_unverified'),
])
def test_bad_catalog_record_never_becomes_zero_cost(changes, reason):
    result = build_procurement(spec([panel()]), [price(**changes)], [])
    assert result['known_purchase_cost_rub'] is None
    assert not result['lines']
    assert result['missing'][0]['reason'] == reason
    assert result['missing'][0]['amount_rub'] is None


def test_no_fuzzy_match_or_ambiguous_first_hit():
    unknown = build_procurement(spec([panel(material='Плита')]), [price()], [])
    assert unknown['missing'][0]['reason'] == 'no_exact_price_match'
    duplicate = build_procurement(spec([panel()]), [price(), price(id=2, unit_price=0)], [])
    assert duplicate['missing'][0]['reason'] == 'ambiguous_price_item'


def test_existing_confirmed_mapping_can_reuse_catalog_price():
    mapping = {'source_name': 'CAD/16', 'source_unit': 'м²', 'price_item_id': 1,
               'grade': 'confirmed', 'confirmed_by': 'technologist'}
    model = spec([panel(material='CAD/16')])
    assert build_procurement(model, [price()], [mapping])['known_purchase_cost_rub'] == '625.25'
    assert build_procurement(model, [price()], [{**mapping, 'confirmed_by': None}])['known_purchase_cost_rub'] is None
    assert build_procurement(model, [price()], [{**mapping, 'source_unit': 'шт'}])['known_purchase_cost_rub'] is None


def test_edges_use_contour_length_and_exact_width_and_thickness():
    edge = {'name': 'Кромка A', 'length_mm': 704, 'side': 1, 'width_mm': 19, 'thickness_mm': .4}
    item = price(id=2, name='Кромка A', sku='E19', category='Кромка', price_unit='м',
                 thickness_mm=.4, unit_price=34, metadata_json={'width_mm': 19})
    model = spec([panel(edges=[edge])])
    result = build_procurement(model, [price(), item], [])
    assert result['lines'][1]['amount_rub'] == '23.94'
    assert result['lines'][1]['quantity_basis'] == 'measured_contour_length'
    wrong = build_procurement(model, [price(), {**item, 'metadata_json': {'width_mm': 43}}], [])
    assert len(wrong['lines']) == 1
    assert wrong['missing'][0]['reason'] == 'edge_dimensions_unverified'
    no_size = deepcopy(model)
    no_size.products[0]['panels'][0]['edges'][0]['width_mm'] = None
    assert len(build_procurement(no_size, [price(), item], [])['lines']) == 1


def test_hardware_candidate_count_is_not_purchase_quantity():
    item = price(name='Петля', sku='H', price_unit='шт', unit_price=357)
    raw = {'name': 'Петля', 'object_count': 20, 'quantity': None, 'purchase_verified': False}
    result = build_procurement(spec(hardware=[raw]), [item], [])
    assert result['known_purchase_cost_rub'] is None
    assert result['missing'][0]['reason'] == 'hardware_purchase_quantity_unverified'
    verified = {**raw, 'quantity': 4, 'unit': 'шт', 'purchase_verified': True}
    assert build_procurement(spec(hardware=[verified]), [item], [])['known_purchase_cost_rub'] == '1428.00'


def test_sheet_price_uses_shared_nesting_count_not_area():
    calls = []

    def nest(parts, sheet_sizes):
        calls.append((parts, sheet_sizes))
        # Contract fixture: geometry engine reports two sheets, not one area-estimate.
        layouts = [SimpleNamespace(parts=[object()]), SimpleNamespace(parts=[object()])]
        return SimpleNamespace(layouts=layouts, sheets_count=2, unplaced=[])

    item = price(price_unit='лист', sheet_width_mm=1200, sheet_height_mm=1000,
                 grain_direction='нет', unit_price=6650)
    model = spec([panel(quantity=2)])
    result = build_procurement(model, [item], [], nest=nest)
    assert result['known_purchase_cost_rub'] == '13300.00'
    assert list(calls[0][1].values()) == [(1200, 1000)]
    assert calls[0][0][0].quantity == 2
    assert result['lines'][0]['quantity_basis'] == 'geometric_sheet_nesting'


def test_sheet_groups_do_not_merge_different_catalog_items():
    keys = []

    def nest(parts, sheet_sizes):
        keys.extend(sheet_sizes)
        return SimpleNamespace(layouts=[SimpleNamespace(parts=[object()])], sheets_count=1, unplaced=[])

    a = price(price_unit='лист', sheet_width_mm=2800, sheet_height_mm=2070, grain_direction='нет')
    b = {**a, 'id': 2, 'name': 'Плита B', 'sku': 'B'}
    model = spec([panel(), panel(source_path='model.2', material='Плита B')])
    result = build_procurement(model, [a, b], [], nest=nest)
    assert len(set(keys)) == 2 and len(result['lines']) == 2


@pytest.mark.parametrize(('change', 'reason'), [
    ({'sheet_width_mm': None}, 'sheet_format_missing'),
    ({'grain_direction': None}, 'grain_convention_unverified'),
    ({'grain_direction': 'по диагонали'}, 'grain_convention_unverified'),
])
def test_sheet_unknown_format_or_texture_blocks_cost(change, reason):
    item = price(price_unit='лист', sheet_width_mm=1200, sheet_height_mm=1000, grain_direction='нет')
    result = build_procurement(spec([panel()]), [{**item, **change}], [], nest=lambda *a, **k: pytest.fail('must not nest'))
    assert result['known_purchase_cost_rub'] is None
    assert result['missing'][0]['reason'] == reason


def test_known_texture_direction_is_passed_to_nesting_with_rotated_sheet():
    seen = {}
    item = price(
        price_unit='лист', sheet_width_mm=2800, sheet_height_mm=2070,
        grain_direction='вдоль',
    )

    def nest(parts, sheet_sizes):
        seen['parts'] = parts
        seen['sizes'] = sheet_sizes
        return SimpleNamespace(
            layouts=[SimpleNamespace(parts=[object()])],
            sheets_count=1, unplaced=[],
        )

    result = build_procurement(spec([panel()]), [item], [], nest=nest)
    assert result['known_purchase_cost_rub'] is not None
    assert seen['parts'][0].grain_direction == 'вдоль'
    assert list(seen['sizes'].values()) == [(2070, 2800)]


def test_unplaced_sheet_parts_do_not_get_a_price():
    item = price(price_unit='лист', sheet_width_mm=1200, sheet_height_mm=1000, grain_direction='нет')
    def nest(*args, **kwargs):
        return SimpleNamespace(layouts=[], sheets_count=0, unplaced=[{'part': 'oversize'}])
    result = build_procurement(spec([panel(length_mm=3000)]), [item], [], nest=nest)
    assert result['missing'][0]['reason'] == 'sheet_nesting_incomplete'
    assert result['known_purchase_cost_rub'] is None


def test_empty_catalog_and_unresolved_objects_remain_visible():
    model = spec([panel()], inventory=[{'index': 3, 'classification': 'profile_candidate', 'source': {'name': 'Профиль'}}])
    result = build_procurement(model, [], [])
    assert result['known_purchase_cost_rub'] is None
    assert {row['reason'] for row in result['missing']} == {'no_exact_price_match', 'profile_candidate'}


def test_pipeline_reads_catalog_and_preserves_partial_status(tmp_path, monkeypatch):
    import json

    from scripts import model_pipeline as pipeline

    raw = {'panels': [{'name': 'Боковина'}], 'objects': [{'path': 'model.1',
           'name': 'Боковина', 'material': 'Плита A', 'w': 1000, 'h': 500,
           'thickness': 16, 'butts': []}]}
    path = tmp_path / 'tree.json'
    path.write_text(json.dumps(raw), encoding='utf-8')
    monkeypatch.setattr(pipeline, 'MODEL', path)
    monkeypatch.setattr(pipeline, 'OUT', tmp_path / 'result')
    monkeypatch.setattr(pipeline, 'JOB_ID', 'job-1')
    monkeypatch.setattr(pipeline, 'MODEL_FILE', 'model.b3d')

    async def read_prices():
        return [price()], []

    monkeypatch.setattr(pipeline, 'load_catalog', read_prices)
    assert pipeline.main() == 0
    result = json.loads((pipeline.OUT / 'MODEL_COST.json').read_text(encoding='utf-8'))
    assert result['job_id'] == 'job-1'
    assert result['known_purchase_cost_rub'] == '625.25'
    assert result['specification_complete'] is False
    assert result['can_issue_kp'] is False and 'cost_default_30' not in result
    assert 'Боковина' in (pipeline.OUT / 'MODEL_SPEC.csv').read_text(encoding='utf-8-sig')


def test_database_failure_does_not_create_new_cost(tmp_path, monkeypatch):
    import json

    from scripts import model_pipeline as pipeline

    path = tmp_path / 'tree.json'
    path.write_text(json.dumps({'panels': [{}], 'objects': []}), encoding='utf-8')
    monkeypatch.setattr(pipeline, 'MODEL', path)
    monkeypatch.setattr(pipeline, 'OUT', tmp_path / 'result')

    async def unavailable():
        raise RuntimeError('database unavailable')

    monkeypatch.setattr(pipeline, 'load_catalog', unavailable)
    with pytest.raises(RuntimeError, match='database unavailable'):
        pipeline.main()
    assert not (pipeline.OUT / 'MODEL_COST.json').exists()


def test_mapping_unit_must_match_actual_price_unit():
    mapping = {'source_name': 'CAD/16', 'source_unit': 'м²', 'price_item_id': 1,
               'grade': 'confirmed', 'confirmed_by': 'technologist'}
    item = price(price_unit='лист', sheet_width_mm=1200, sheet_height_mm=1000, grain_direction='нет')
    result = build_procurement(spec([panel(material='CAD/16')]), [item], [mapping],
                               nest=lambda *a, **k: pytest.fail('must not nest'))
    assert result['known_purchase_cost_rub'] is None
    assert result['missing'][0]['reason'] == 'unit_conversion_required'


def drawer_price(**changes):
    row = price(
        id=77,
        name='Ящик стандартный СТАРТ h=116',
        sku='DRW-116',
        category='Ящики',
        price_unit='шт',
        thickness_mm=None,
        metadata_json={'width_mm': 500, 'height_mm': 116},
    )
    return {**row, **changes}


def test_factory_drawer_system_is_selected_by_nominal_width():
    system = {'name': 'Короб ящика х500', 'nominal_width_mm': 500, 'height_mm': 120}
    item, reason, _ = select_drawer_system(system, [drawer_price()])
    assert reason is None
    assert item['id'] == 77

    # Цена есть, но ширина в прайсе не подтверждена: растягивать нельзя.
    no_width = drawer_price(metadata_json=None)
    item, reason, preview = select_drawer_system(system, [no_width])
    assert item is None
    assert reason == 'drawer_system_width_unverified'
    assert preview[0]['id'] == 77


def test_factory_drawer_is_selected_by_actual_installation_dimensions():
    system = {
        'name': 'Короб ящика х500',
        'nominal_width_mm': 500,
        'height_mm': 120,
        'installation_width_mm': 608,
        'installation_height_mm': 120,
        'installation_depth_mm': 500,
    }
    fits = drawer_price(metadata_json={
        'outer_width_mm': 607, 'outer_height_mm': 116, 'outer_depth_mm': 500,
    })
    too_wide = drawer_price(id=78, metadata_json={
        'outer_width_mm': 620, 'outer_height_mm': 116, 'outer_depth_mm': 500,
    })
    item, reason, _ = select_drawer_system(system, [too_wide, fits])
    assert reason is None
    assert item['id'] == 77

    no_dims = drawer_price(id=79, metadata_json={'width_mm': 500, 'height_mm': 116})
    item, reason, preview = select_drawer_system(system, [no_dims])
    assert item is None
    assert reason == 'drawer_system_geometry_unverified'
    assert preview == []

    item, reason, _ = select_drawer_system(system, [too_wide, fits], preferred=too_wide)
    assert item is None
    assert reason == 'drawer_system_not_in_catalog'


def test_drawer_system_is_not_priced_as_a_panel_without_confirmed_width():
    inventory = [{
        'index': 0,
        'classification': 'drawer_system_candidate',
        'source': {'name': 'Короб ящика х500', 'nominal_width_mm': 500,
                   'height_mm': 120},
    }]
    result = build_procurement(
        spec(inventory=inventory), [drawer_price(metadata_json=None)], [],
        drawer_candidates=[drawer_price(metadata_json=None)],
    )
    assert result['lines'] == []
    assert result['missing'][0]['reason'] == 'drawer_system_width_unverified'
    assert result['missing'][0]['category'] == 'price_not_mapped'
