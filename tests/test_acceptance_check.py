"""Исполняемая приёмка: критерии и блокеры."""

from __future__ import annotations

from scripts.acceptance_check import evaluate


def _passing_data() -> dict:
    return {
        "reference_dataset": {
            "total": 32,
            "level_A": 10,
            "level_B": 10,
            "level_C": 12,
        },
        "templates": {
            "templates": 15,
            "configurations": 45,
            "problems": [],
        },
        "template_cost": {
            "configurations": 45,
            "problems": [],
        },
        "technological": {
            "products": [
                {"id": str(index), "error": 0.02}
                for index in range(5)
            ],
            "problems": [],
        },
        "semi_auto": {
            "confirmed": {
                "error_to_C": 4.6,
                "seconds": 0.1,
                "can_issue_kp": True,
            },
            "targets": {"exports_ok": True},
        },
        "nesting": {
            "algorithms": ["guillotine", "maxrects", "shelf", "skyline"],
            "projects": [{"project": "demo"}],
        },
        "led": {"ok": True, "count": 7},
        "auto_standard": {
            "cost_price": 89457.02,
            "error_to_C": 2.12,
            "can_issue_kp": True,
        },
        "performance": {
            "median_seconds": 73.0,
            "max_seconds": 177.3,
            "target_seconds": 120,
            "median_ok": True,
            "count": 5,
            "manager_intervention": {"share": 1.0},
        },
        "reconstruction_supplement": {
            "coverage_filtered": {
                "count": 5,
                "mean_error": 0.0378,
                "max_error": 0.0692,
            }
        },
        "artifacts": {
            "commit": "test",
            "generated_at": "2026-12-13T00:00:00",
            "fresh": True,
            "missing": [],
        },
        "module_library": {
            "count": 46,
            "confirmed": 10,
            "reconstructed": 15,
            "modules": [
                {
                    "id": "tpl:lower_door",
                    "functional_type": "lower_base",
                    "dimensions": {},
                    "construction": {},
                    "facades": {},
                    "drawers": {},
                    "source": "test",
                    "confirmed": False,
                    "assumptions": [],
                    "status": "hypothesis",
                    "template_version": "2026-12-13",
                    "rules": {},
                    "parts": [],
                    "relations": [],
                },
                {
                    "id": "rec:01:720",
                    "functional_type": "reconstructed_cabinet",
                    "dimensions": {},
                    "construction": {},
                    "facades": {},
                    "drawers": {},
                    "source": "pro100_details",
                    "confirmed": False,
                    "assumptions": [],
                    "source_project": "project",
                    "source_version": "sha",
                    "status": "reconstructed",
                    "template_version": "2026-12-13",
                    "rules": {},
                    "parts": [],
                    "relations": [],
                },
            ],
        },
        "dataset_mapping": {"projects": 51, "books": 76, "matched": 36},
        "variants": {
            "checks": {
                "count": 3,
                "tiers": True,
                "distinct_materials": True,
                "prices_ordered": True,
                "can_issue_all": True,
                "no_missing_prices": True,
            }
        },
        "parser": {
            "ok": True,
            "pieces": 6748,
            "area_m2": 1932.965444,
            "unique_pieces": 6402,
            "unique_area_m2": 1776.062613,
        },
        "pricing": {
            "holdout": {"cost_error": {"count": 10, "mean": 0.0, "max": 0.0}},
            "cohort": {"count": 41, "mean": 0.0162, "max": 0.0468},
        },
        "recognition": [
            {
                "page": "0001",
                "consensus_doors": 2,
                "truth_doors": 2,
                "reliable": True,
                "consensus_ok": True,
            }
        ],
        "reconstruction": {
            "accepted": 10,
            "error": {"count": 10, "mean": 0.02, "max": 0.08},
        },
        "reconstruction_comparable": {
            "count": 1,
            "error": {"count": 1, "mean": 0.019, "max": 0.019},
        },
        "design": {
            "manager_variants": 6,
            "cash_error": {"count": 6, "mean": 0.02, "max": 0.05},
        },
    }


def test_all_criteria_pass() -> None:
    report = evaluate(_passing_data())
    assert report["ok"] is True
    assert report["blockers"] == []


def test_parser_control_failure_blocks() -> None:
    data = _passing_data()
    data["parser"]["ok"] = False
    report = evaluate(data)
    assert report["ok"] is False
    assert any("парсер" in blocker for blocker in report["blockers"])


def test_cost_holdout_out_of_tolerance_blocks() -> None:
    data = _passing_data()
    data["pricing"]["holdout"]["cost_error"] = {"count": 10, "mean": 0.06, "max": 0.12}
    report = evaluate(data)
    assert report["ok"] is False
    assert any("holdout" in blocker for blocker in report["blockers"])


def test_recognition_must_be_reliable_and_exact() -> None:
    data = _passing_data()
    data["recognition"][0]["reliable"] = False
    report = evaluate(data)
    assert report["ok"] is False
    assert any("двери" in blocker for blocker in report["blockers"])


def test_reconstruction_over_tolerance_blocks() -> None:
    data = _passing_data()
    data["reconstruction"]["error"] = {"count": 3, "mean": 0.89, "max": 0.89}
    report = evaluate(data)
    assert report["ok"] is False
    assert any("стоимость" in blocker for blocker in report["blockers"])


def test_empty_holdout_is_not_a_pass() -> None:
    data = _passing_data()
    data["pricing"]["holdout"]["cost_error"] = {"count": 0}
    report = evaluate(data)
    assert report["ok"] is False


def test_small_reference_dataset_blocks() -> None:
    data = _passing_data()
    data["reference_dataset"]["total"] = 12
    report = evaluate(data)
    assert report["ok"] is False


def test_design_price_over_tolerance_blocks() -> None:
    data = _passing_data()
    data["design"]["cash_error"] = {"count": 6, "mean": 0.59, "max": 0.62}
    report = evaluate(data)
    assert report["ok"] is False


def test_template_problem_blocks() -> None:
    data = _passing_data()
    data["templates"]["problems"] = ["x: без кромки"]
    report = evaluate(data)
    assert report["ok"] is False


def test_template_zero_cost_blocks() -> None:
    data = _passing_data()
    data["template_cost"]["problems"] = ["x: нулевая стоимость"]
    report = evaluate(data)
    assert report["ok"] is False


def test_semi_mode_requires_exports() -> None:
    data = _passing_data()
    data["semi_auto"]["targets"]["exports_ok"] = False
    report = evaluate(data)
    assert report["modes"]["semi_auto"]["ok"] is False


def test_full_supplement_above_five_percent_blocks() -> None:
    data = _passing_data()
    data["reconstruction_supplement"]["coverage_filtered"]["mean_error"] = 0.08
    report = evaluate(data)
    assert report["ok"] is False


def test_processing_time_over_target_blocks() -> None:
    data = _passing_data()
    data["performance"]["median_ok"] = False
    report = evaluate(data)
    assert report["ok"] is False


def test_technological_error_blocks() -> None:
    data = _passing_data()
    data["technological"]["products"][0]["error"] = 0.2
    report = evaluate(data)
    assert report["ok"] is False


def test_variants_without_distinct_materials_block() -> None:
    data = _passing_data()
    data["variants"]["checks"]["distinct_materials"] = False
    report = evaluate(data)
    assert report["ok"] is False
