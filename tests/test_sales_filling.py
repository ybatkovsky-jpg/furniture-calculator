from copy import deepcopy

import pytest

from app.services.sales_filling import propose_kitchen_filling


def front(fid, kind, **kwargs):
    return {"id": fid, "kind": kind, "width_mm": 400, "height_mm": 200, **kwargs}


def module(mid, kind, fronts, **kwargs):
    return {
        "id": mid, "kind": kind, "width_mm": 800,
        "height_mm": 720, "depth_mm": 560, "fronts": fronts, **kwargs,
    }


def test_one_cutlery_default_and_cooking_zone_priority():
    rows = [
        module("A", "drawer_base", [
            front("A1", "drawer", storage_class="shallow"),
            front("A2", "drawer", storage_class="deep"),
            front("A3", "drawer", storage_class="deep"),
        ]),
        module("B", "drawer_base", [
            front("B1", "drawer", storage_class="shallow"),
        ], zone="prep"),
        module("C", "drawer_base", [
            front("C1", "drawer", storage_class="deep"),
        ], zone="cooking"),
    ]
    original = deepcopy(rows)
    result = propose_kitchen_filling(rows)
    by_id = {f["id"]: f for m in result["modules"] for f in m["fronts"]}
    assert by_id["B1"]["purpose_proposal"] == "cutlery"
    assert by_id["A1"]["purpose_proposal"] == "utensils"
    assert by_id["C1"]["purpose_proposal"] == "pots"
    assert result["purpose_counts"]["cutlery"] == 1
    assert result["visible_front_count"] == 5
    assert rows == original
    assert all(f["hardware_requirements"][0]["quantity"] == 1 for f in by_id.values())
    assert result["client_price_allowed"] is False
    assert result["production_ready"] is False


def test_hinges_require_explicit_load_envelope_and_gaslift_exception():
    # Synthetic limits for logic tests only, not company/manufacturer defaults.
    policy = {
        "max_height_mm": 720, "max_width_mm": 450, "max_mass_kg": 6,
        "source": "synthetic-test", "system_id": "test-hinge", "soft_close": True,
    }
    rows = [module("A", "upper_base", [
        front("A1", "hinged", height_mm=700, mass_kg=5),
        front("A2", "hinged", height_mm=800, mass_kg=5),
        front("A3", "hinged", height_mm=700),
        front("A4", "lift", lift_system="gaslift"),
        front("A5", "lift"),
    ], shelves=0)]
    result = propose_kitchen_filling(rows, hinge_policy=policy)
    reqs = [f["hardware_requirements"][0] for f in result["modules"][0]["fronts"]]
    assert [r["quantity"] for r in reqs] == [2, None, None, None, None]
    assert reqs[0]["soft_close_required"] is True
    assert reqs[3]["separate_hinges_soft_close_required"] is False
    assert reqs[4]["separate_hinges_soft_close_required"] is True
    assert result["modules"][0]["filling_proposal"]["shelves"] == 0


def test_no_guessed_shelves_or_service_space_storage():
    rows = [
        module("sink", "lower_sink", [front("s1", "hinged")]),
        module("oven", "lower_oven", [front("o1", "appliance")]),
        module("upper", "upper_base", [front("u1", "hinged")]),
    ]
    result = propose_kitchen_filling(
        rows, shelf_defaults={"lower_sink": 1, "lower_oven": 2, "upper_base": 2}
    )
    by_id = {m["id"]: m["filling_proposal"] for m in result["modules"]}
    assert by_id["sink"]["shelves"] is None
    assert by_id["oven"]["shelves"] is None
    assert by_id["upper"]["shelves"] == 2
    assert by_id["upper"]["shelf_source"] == "caller_company_default"


def test_explicit_purpose_preserved_and_unknowns_not_silently_zeroed():
    rows = [
        module("A", "drawer_base", [
            front("A1", "drawer", purpose="cutlery"),
            front("A2", "drawer", storage_class="shallow"),
            front("A3", "unknown", height_mm=None),
        ], depth_mm=None),
    ]
    result = propose_kitchen_filling(rows)
    assert result["modules"][0]["fronts"][0]["purpose_proposal"] == "cutlery"
    assert result["modules"][0]["fronts"][1]["purpose_proposal"] == "utensils"
    assert result["purpose_counts"]["cutlery"] == 1
    assert {"module": "A", "field": "depth_mm"} in result["unresolved"]
    assert {"front": "A3", "field": "kind"} in result["unresolved"]
    assert result["visible_front_count"] == 3


def test_duplicate_ids_rejected():
    with pytest.raises(ValueError, match="duplicate front"):
        propose_kitchen_filling([
            module("A", "lower_base", [front("F", "hinged")]),
            module("B", "lower_base", [front("F", "hinged")]),
        ])
